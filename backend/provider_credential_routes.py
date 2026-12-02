"""The provider-credential routes (moved out of commands_api in external
audit 35-02, slice 10, verbatim; no behaviour change): GET /providers, the
Google OAuth start and callback, PUT /providers/{provider} and
DELETE /providers/{provider}/{account_label}, with the models, provider sets
and the ownership check they use (ProviderCredentialInput, GoogleOAuthStart,
_COMMAND_PROVIDERS, _AGENT_SELF_SERVICE_PROVIDERS,
_require_own_credential_or_broker, _label_member_active).

commands_api includes this module's router where the routes used to be
declared (after GET /approvals, before GET /{command_id}), so GET /providers
is still matched before /{command_id} can capture it, and every path, method
and position is unchanged. The router has no prefix, tags or dependencies of
its own: it inherits /api/commands and the "commands" tag from commands_api's
router, as before. The OAuth callback still takes no context dependency (the
HMAC state plus the browser-binding cookie authenticate it). logger is still
'oracle.commands'.

commands_api re-exports the five route functions and the names sales_api and
the tests import from it (ProviderCredentialInput, GoogleOAuthStart,
_require_own_credential_or_broker, _AGENT_SELF_SERVICE_PROVIDERS), so
commands_api.X is provider_credential_routes.X and sales_api still calls the
same store/disable functions. _label_member_active and _COMMAND_PROVIDERS are
not re-exported: a stale patch of them on commands_api raises AttributeError.

Monkeypatching: the shared services the routes call stay defined in (or
imported by) commands_api, because other modules and code that stays there
use them: tenant_tx, require_feature, encrypt_pii, decrypt_pii, _provider_key,
_google_oauth_settings, _exchange_google_oauth_code and revoke_google_token.
Each is reached below through a forwarder that looks the commands_api name up
when called (the send_bookkeeping.tenant_tx pattern), so a test that replaces
commands_api.<name> still replaces what these routes call, exactly as before
the move; a test may also patch provider_credential_routes.<name> directly.
Every other name the routes read (the OAuth constants, _pkce_challenge,
_oauth_browser_binding, _oauth_return_url, GoogleOAuthError, ledger, Role,
require_role, ...) resolves in this module, so a test that replaces one of
them for these routes must patch provider_credential_routes. ledger is the
shared audit_ledger object, so a patch of commands_api.ledger.record still
applies.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
import secrets
import urllib.parse
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.responses import RedirectResponse, Response

from audit_ledger import AuditCategory, ledger
from google_oauth_client import (
    _GOOGLE_AUTH_URL,
    _GOOGLE_SCOPES,
    _OAUTH_BINDING_COOKIE,
    _OAUTH_BINDING_PATH,
    _OAUTH_STATE_TTL,
    GoogleOAuthError,
    _oauth_browser_binding,
    _oauth_return_url,
    _pkce_challenge,
)
from platform_policy import Feature
from tenancy import Role, TenantContext, require_context, require_role

logger = logging.getLogger("oracle.commands")

router = APIRouter()


# Call-time forwarders to commands_api (see the module docstring). Each imports
# commands_api when called: commands_api imports this module.
def tenant_tx(*args: Any, **kwargs: Any) -> Any:
    import commands_api

    return commands_api.tenant_tx(*args, **kwargs)


def require_feature(*args: Any, **kwargs: Any) -> Any:
    import commands_api

    return commands_api.require_feature(*args, **kwargs)


def encrypt_pii(*args: Any, **kwargs: Any) -> Any:
    import commands_api

    return commands_api.encrypt_pii(*args, **kwargs)


def decrypt_pii(*args: Any, **kwargs: Any) -> Any:
    import commands_api

    return commands_api.decrypt_pii(*args, **kwargs)


def _provider_key(*args: Any, **kwargs: Any) -> Any:
    import commands_api

    return commands_api._provider_key(*args, **kwargs)


def _google_oauth_settings(*args: Any, **kwargs: Any) -> Any:
    import commands_api

    return commands_api._google_oauth_settings(*args, **kwargs)


def _exchange_google_oauth_code(*args: Any, **kwargs: Any) -> Any:
    import commands_api

    return commands_api._exchange_google_oauth_code(*args, **kwargs)


def revoke_google_token(*args: Any, **kwargs: Any) -> Any:
    import commands_api

    return commands_api.revoke_google_token(*args, **kwargs)


class ProviderCredentialInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    account_label: str = Field(default="default", min_length=1, max_length=120)
    token: str = Field(min_length=8, max_length=20_000)
    refresh_token: Optional[str] = Field(default=None, min_length=8, max_length=20_000)
    scopes: list[str] = Field(default_factory=list, max_length=100)
    expires_at: Optional[datetime] = None


class GoogleOAuthStart(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    return_path: str = Field(default="/", min_length=1, max_length=500)

    @field_validator("return_path")
    @classmethod
    def validate_return_path(cls, value: str) -> str:
        if not value.startswith("/") or value.startswith("//"):
            raise ValueError("return_path must be a local application path")
        return value


_COMMAND_PROVIDERS = {"google", "smtp", "twilio"}
# Providers an agent may self-manage, scoped to their own account_label.
# store/disable here and validate in sales_api.py all share this list so a
# new self-service provider is added once, not independently at each site.
_AGENT_SELF_SERVICE_PROVIDERS = {"google", "smtp"}


def _require_own_credential_or_broker(
    ctx: TenantContext, provider: str, account_label: str, *, action: str
) -> None:
    if ctx.role is Role.AGENT:
        if provider not in _AGENT_SELF_SERVICE_PROVIDERS or account_label != ctx.agent_id:
            raise HTTPException(
                status_code=403,
                detail=(
                    f"Agents may {action} only their own Google OAuth credential or "
                    "their own SMTP mail identity."
                ),
            )
    else:
        require_role(ctx, Role.BROKER_OWNER)


@router.get("/providers")
async def provider_status(ctx: TenantContext = Depends(require_context)):
    require_feature(Feature.AUTOMATION)
    async with tenant_tx(ctx) as conn:
        if ctx.role in {Role.BROKER_OWNER, Role.PLATFORM_ADMIN}:
            rows = await conn.fetch(
                """
                SELECT id,provider,account_label,scopes,expires_at,last_validated_at,
                       disabled_at,created_by,created_at,updated_at
                  FROM provider_credentials
                 WHERE provider=ANY($1::text[]) ORDER BY provider,account_label
                """,
                sorted(_COMMAND_PROVIDERS),
            )
        else:
            rows = await conn.fetch(
                """
                SELECT id,provider,account_label,scopes,expires_at,last_validated_at,
                       disabled_at,created_by,created_at,updated_at
                  FROM provider_credentials
                 WHERE provider=ANY($2::text[]) AND account_label=$1
                 ORDER BY provider,updated_at DESC
                """,
                ctx.agent_id,
                # Everything an agent may manage themselves, so a saved SMTP
                # identity shows as connected (it used to list Google only).
                sorted(_AGENT_SELF_SERVICE_PROVIDERS),
            )
    return {
        "providers": [
            {
                **dict(row),
                "id": str(row["id"]),
                **{
                    key: row[key].isoformat() if row[key] else None
                    for key in ("expires_at", "last_validated_at", "disabled_at", "created_at", "updated_at")
                },
                "credential_exposed": False,
            }
            for row in rows
        ]
    }


@router.post("/providers/google/oauth/start")
async def start_google_oauth(
    body: GoogleOAuthStart,
    response: Response,
    ctx: TenantContext = Depends(require_context),
):
    """Create a tenant-bound, single-use Google OAuth + PKCE authorization."""
    require_feature(Feature.AUTOMATION)
    client_id, _client_secret, redirect_uri = _google_oauth_settings()
    state_token = secrets.token_urlsafe(32)
    state_hash = hashlib.sha256(state_token.encode("ascii")).hexdigest()
    code_verifier = secrets.token_urlsafe(64)
    challenge = _pkce_challenge(code_verifier)
    expires_at = datetime.now(timezone.utc) + _OAUTH_STATE_TTL
    key = _provider_key(ctx.tenant_id)
    async with tenant_tx(ctx) as conn:
        verifier_ciphertext = await encrypt_pii(conn, code_verifier, key)
        await conn.execute(
            """
            INSERT INTO oauth_authorization_states (
                tenant_id,provider,state_hash,account_label,
                code_verifier_ciphertext,redirect_uri,return_path,scopes,
                expires_at,created_by
            ) VALUES ($1::uuid,'google',$2,$3,$4,$5,$6,$7::text[],$8,$9)
            """,
            ctx.tenant_id,
            state_hash,
            ctx.agent_id,
            verifier_ciphertext,
            redirect_uri,
            body.return_path,
            list(_GOOGLE_SCOPES),
            expires_at,
            ctx.agent_id,
        )
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(_GOOGLE_SCOPES),
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
        "state": state_token,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    # Bind the flow to this browser. The state alone was the whole credential,
    # so a user in one brokerage could start a flow and send the genuine Google
    # consent URL to someone else; their consent stored THEIR Google tokens in
    # the starter's tenant. SameSite=Lax still rides Google's top-level redirect.
    import config as _config

    response.set_cookie(
        _OAUTH_BINDING_COOKIE,
        _oauth_browser_binding(state_hash),
        max_age=int(_OAUTH_STATE_TTL.total_seconds()),
        httponly=True,
        secure=not _config.IS_DEV,
        samesite="lax",
        path=_OAUTH_BINDING_PATH,
    )
    return {
        "provider": "google",
        "authorization_url": f"{_GOOGLE_AUTH_URL}?{urllib.parse.urlencode(params)}",
        "expires_at": expires_at.isoformat(),
    }


async def _label_member_active(conn: Any, tenant_id: str, account_label: str) -> Optional[bool]:
    """Whether the brokerage member this credential label names is still
    active: None when no member carries the label (a shared label such as
    'default'). FOR SHARE: an offboarding (which locks the user FOR UPDATE)
    either commits first, and the upsert sees the member inactive, or waits
    for the upsert, and then disables and marks the row it wrote (review of
    22.7: a callback finishing after the offboarding inserted an ACTIVE
    credential for the departed agent)."""
    return await conn.fetchval(
        "SELECT is_active FROM users WHERE tenant_id=$1::uuid AND lower(agent_id)=lower($2) FOR SHARE",
        tenant_id, account_label)


@router.get("/providers/google/oauth/callback", include_in_schema=False)
async def finish_google_oauth(
    request: Request,
    state_token: str = Query(alias="state", min_length=20, max_length=200),
    code: Optional[str] = Query(default=None, min_length=1, max_length=4_000),
    provider_error: Optional[str] = Query(default=None, alias="error", max_length=200),
):
    """Consume a Google callback without a browser JWT. The random state proves
    the flow; the binding cookie proves this browser started it."""
    state_hash = hashlib.sha256(state_token.encode("utf-8")).hexdigest()
    binding = request.cookies.get(_OAUTH_BINDING_COOKIE, "")
    if not binding or not hmac.compare_digest(binding, _oauth_browser_binding(state_hash)):
        raise HTTPException(
            status_code=400,
            detail="Finish connecting Google in the same browser you started from.",
        )
    platform_ctx = TenantContext(
        agent_id="google-oauth-callback",
        tenant_id=os.getenv(
            "ORACLE_PLATFORM_TENANT_ID", "00000000-0000-0000-0000-000000000000"
        ),
        role=Role.PLATFORM_ADMIN,
    )
    async with tenant_tx(platform_ctx) as conn:
        row = await conn.fetchrow(
            """
            UPDATE oauth_authorization_states
               SET consumed_at=now()
             WHERE provider='google' AND state_hash=$1
               AND consumed_at IS NULL AND expires_at > now()
            RETURNING id,tenant_id,account_label,code_verifier_ciphertext,
                      redirect_uri,return_path,scopes,created_by
            """,
            state_hash,
        )
        if row is None:
            raise HTTPException(status_code=400, detail="OAuth state is invalid, expired, or already used.")
        tenant_id = str(row["tenant_id"])
        code_verifier = await decrypt_pii(
            conn,
            row["code_verifier_ciphertext"],
            _provider_key(tenant_id),
        )

    if provider_error or not code:
        return RedirectResponse(
            _oauth_return_url(row["return_path"], "denied"),
            status_code=status.HTTP_303_SEE_OTHER,
        )

    try:
        client_id, client_secret, configured_redirect = _google_oauth_settings()
        if configured_redirect != row["redirect_uri"]:
            raise GoogleOAuthError("OAuth redirect configuration changed; start again.")
        token_data = await _exchange_google_oauth_code(
            code=code,
            code_verifier=code_verifier,
            client_id=client_id,
            client_secret=client_secret,
            redirect_uri=row["redirect_uri"],
        )
    except (GoogleOAuthError, HTTPException):
        return RedirectResponse(
            _oauth_return_url(row["return_path"], "error"),
            status_code=status.HTTP_303_SEE_OTHER,
        )

    access_token = str(token_data["access_token"])
    refresh_token = str(token_data.get("refresh_token") or "") or None
    if len(access_token) > 20_000 or (refresh_token and len(refresh_token) > 20_000):
        raise HTTPException(status_code=502, detail="Google returned an invalid credential payload.")
    try:
        expires_in = max(1, min(int(token_data.get("expires_in") or 3_600), 86_400))
    except (TypeError, ValueError):
        expires_in = 3_600
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=expires_in)
    returned_scopes = str(token_data.get("scope") or "").split()
    scopes = returned_scopes or list(row["scopes"] or _GOOGLE_SCOPES)
    callback_ctx = TenantContext(
        agent_id=str(row["created_by"]), tenant_id=tenant_id, role=Role.AGENT
    )
    key = _provider_key(tenant_id)
    from privacy_lifecycle import REVOCATION_MARKS

    async with tenant_tx(callback_ctx) as conn:
        encrypted_access = await encrypt_pii(conn, access_token, key)
        encrypted_refresh = (
            await encrypt_pii(conn, refresh_token, key) if refresh_token else None
        )
        # A member offboarded since the flow started connects nothing.
        member_active = await _label_member_active(conn, tenant_id, str(row["account_label"]))
        # A row offboarding marked for revocation is never overwritten: its
        # token is the only handle on the old grant (external audit 22.7).
        credential = None if member_active is False else await conn.fetchrow(
            """
            INSERT INTO provider_credentials (
                tenant_id,provider,account_label,token_ciphertext,
                refresh_ciphertext,scopes,expires_at,last_validated_at,created_by,
                validation_status,validation_error,validated_capabilities
            ) VALUES ($1::uuid,'google',$2,$3,$4,$5::text[],$6,now(),$7,
                      'valid',NULL,'{"email":true,"calendar":true}'::jsonb)
            ON CONFLICT (tenant_id,provider,account_label) DO UPDATE SET
                token_ciphertext=EXCLUDED.token_ciphertext,
                refresh_ciphertext=COALESCE(
                    EXCLUDED.refresh_ciphertext,provider_credentials.refresh_ciphertext
                ),
                scopes=EXCLUDED.scopes,expires_at=EXCLUDED.expires_at,
                last_validated_at=now(),validation_status='valid',validation_error=NULL,
                validated_capabilities=EXCLUDED.validated_capabilities,
                disabled_at=NULL,updated_at=now()
            WHERE provider_credentials.validation_error IS NULL
               OR provider_credentials.validation_error <> ALL($8::text[])
            RETURNING id
            """,
            tenant_id,
            str(row["account_label"]),
            encrypted_access,
            encrypted_refresh,
            scopes,
            expires_at,
            str(row["created_by"]),
            list(REVOCATION_MARKS),
        )
    if credential is None:
        # The new tokens are stored nowhere, so the grant they belong to is
        # revoked now rather than left at Google with nobody holding it (for
        # the same Google account this also ends the old grant).
        outcome = "member_inactive" if member_active is False else "revocation_pending"
        logger.warning("google connect refused: %s", outcome)
        try:
            await revoke_google_token(refresh_token or access_token)
        except Exception as exc:  # noqa: BLE001 - best effort; the refusal stands either way
            logger.warning("revoking the refused Google grant failed: %s", type(exc).__name__)
        return RedirectResponse(
            _oauth_return_url(row["return_path"], outcome),
            status_code=status.HTTP_303_SEE_OTHER,
        )
    await ledger.record(
        category=AuditCategory.USER_STATE_CHANGE,
        action="google_oauth_connected",
        tenant_id=tenant_id,
        user_id=str(row["created_by"]),
        target_id=str(credential["id"]),
        metadata={"scopes": scopes, "credential_exposed": False},
    )
    return RedirectResponse(
        _oauth_return_url(row["return_path"], "connected"),
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.put("/providers/{provider}")
async def store_provider_credential(
    provider: str,
    body: ProviderCredentialInput,
    ctx: TenantContext = Depends(require_context),
):
    require_feature(Feature.AUTOMATION)
    provider = provider.lower()
    if provider not in _COMMAND_PROVIDERS:
        raise HTTPException(status_code=422, detail="Unsupported command provider.")
    _require_own_credential_or_broker(ctx, provider, body.account_label, action="manage")
    key = _provider_key(ctx.tenant_id)
    from privacy_lifecycle import REVOCATION_MARKS

    async with tenant_tx(ctx) as conn:
        encrypted = await encrypt_pii(conn, body.token, key)
        refresh = await encrypt_pii(conn, body.refresh_token, key) if body.refresh_token else None
        if await _label_member_active(conn, ctx.tenant_id, body.account_label) is False:
            raise HTTPException(
                status_code=409,
                detail="That member is no longer active in this brokerage.",
            )
        # Never overwrite a row offboarding marked for revocation (22.7).
        row = await conn.fetchrow(
            """
            INSERT INTO provider_credentials (
                tenant_id,provider,account_label,token_ciphertext,
                refresh_ciphertext,scopes,expires_at,last_validated_at,created_by,
                validation_status,validation_error,validated_capabilities
            ) VALUES ($1::uuid,$2,$3,$4,$5,$6::text[],$7,NULL,$8,
                      'unverified',NULL,'{}'::jsonb)
            ON CONFLICT (tenant_id,provider,account_label) DO UPDATE SET
                token_ciphertext=EXCLUDED.token_ciphertext,
                refresh_ciphertext=EXCLUDED.refresh_ciphertext,
                scopes=EXCLUDED.scopes,expires_at=EXCLUDED.expires_at,
                last_validated_at=NULL,validation_status='unverified',
                validation_error=NULL,validated_capabilities='{}'::jsonb,
                disabled_at=NULL,updated_at=now()
            WHERE provider_credentials.validation_error IS NULL
               OR provider_credentials.validation_error <> ALL($9::text[])
            RETURNING id,provider,account_label,scopes,expires_at,last_validated_at
            """,
            ctx.tenant_id,
            provider,
            body.account_label,
            encrypted,
            refresh,
            body.scopes,
            body.expires_at,
            ctx.agent_id,
            list(REVOCATION_MARKS),
        )
    if row is None:
        raise HTTPException(
            status_code=409,
            detail="This account's earlier connection is still being removed. Try again later.",
        )
    return {
        **dict(row),
        "id": str(row["id"]),
        "expires_at": row["expires_at"].isoformat() if row["expires_at"] else None,
        # A freshly stored credential is deliberately unverified, so this column
        # is NULL until the first validation run — never assume a datetime here.
        "last_validated_at": (
            row["last_validated_at"].isoformat() if row["last_validated_at"] else None
        ),
        "credential_exposed": False,
    }


@router.delete("/providers/{provider}/{account_label}")
async def disable_provider_credential(
    provider: str,
    account_label: str,
    ctx: TenantContext = Depends(require_context),
):
    require_feature(Feature.AUTOMATION)
    provider = provider.lower()
    _require_own_credential_or_broker(ctx, provider, account_label, action="disable")
    async with tenant_tx(ctx) as conn:
        row = await conn.fetchrow(
            """
            UPDATE provider_credentials SET disabled_at=now()
             WHERE provider=$1 AND account_label=$2 AND disabled_at IS NULL
            RETURNING id
            """,
            provider,
            account_label,
        )
    if row is None:
        raise HTTPException(status_code=404, detail="Provider credential not found.")
    return {"disabled": True, "id": str(row["id"])}

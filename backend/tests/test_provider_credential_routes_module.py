"""The provider-credential routes moved to provider_credential_routes.py
(external audit 35-02, slice 10).

The routes and the names sales_api and the tests import are re-exported, so
the re-exports must be the real objects, served from the commands router at
their old position (GET /providers before GET /{command_id} can capture it).
The shared services the routes call stay on commands_api and are reached
through call-time forwarders, so a patch of commands_api.<name> still reaches
the routes. Names that live only in the new module must not linger on
commands_api, or a patch of them there would silently miss.
"""
from __future__ import annotations

import pytest

import commands_api
import provider_credential_routes as pcr

RE_EXPORTS = (
    "GoogleOAuthStart",
    "ProviderCredentialInput",
    "_AGENT_SELF_SERVICE_PROVIDERS",
    "_require_own_credential_or_broker",
    "disable_provider_credential",
    "finish_google_oauth",
    "provider_status",
    "start_google_oauth",
    "store_provider_credential",
)

ROUTES = (
    ("/api/commands/providers", "GET", "provider_status"),
    ("/api/commands/providers/google/oauth/start", "POST", "start_google_oauth"),
    ("/api/commands/providers/google/oauth/callback", "GET", "finish_google_oauth"),
    ("/api/commands/providers/{provider}", "PUT", "store_provider_credential"),
    ("/api/commands/providers/{provider}/{account_label}", "DELETE", "disable_provider_credential"),
)

FORWARDERS = (
    "tenant_tx",
    "require_feature",
    "encrypt_pii",
    "decrypt_pii",
    "_provider_key",
    "_google_oauth_settings",
    "_exchange_google_oauth_code",
    "revoke_google_token",
)


@pytest.mark.parametrize("name", RE_EXPORTS)
def test_commands_api_re_exports_the_real_object(name):
    assert getattr(commands_api, name) is getattr(pcr, name)


@pytest.mark.parametrize("path,method,name", ROUTES)
def test_the_route_is_served_from_the_commands_router(path, method, name):
    served = {(r.path, m, r.endpoint) for r in commands_api.router.routes for m in getattr(r, "methods", ())}
    assert (path, method, getattr(pcr, name)) in served


def test_the_routes_keep_their_position_between_approvals_and_command_detail():
    paths = [(r.path, tuple(sorted(getattr(r, "methods", None) or ()))) for r in commands_api.router.routes]
    approvals = paths.index(("/api/commands/approvals", ("GET",)))
    detail = paths.index(("/api/commands/{command_id}", ("GET",)))
    assert [p for p, _ in paths[approvals + 1:detail]] == [p for p, _, _ in ROUTES]


@pytest.mark.parametrize("name", ("_label_member_active", "_COMMAND_PROVIDERS"))
def test_module_only_names_do_not_linger_on_commands_api(name):
    assert not hasattr(commands_api, name)
    assert hasattr(pcr, name)


@pytest.mark.parametrize("name", FORWARDERS)
def test_the_forwarder_reaches_a_commands_api_patch(monkeypatch, name):
    seen: list[tuple] = []

    def stand_in(*args, **kwargs):
        seen.append((args, kwargs))
        return "patched"

    monkeypatch.setattr(commands_api, name, stand_in)
    assert getattr(pcr, name)("a", k=1) == "patched"
    assert seen == [(("a",), {"k": 1})]


def test_the_key_forwarder_runs_the_real_helper(monkeypatch):
    from fastapi import HTTPException

    monkeypatch.delenv("ORACLE_ENCRYPTION_MASTER_KEY", raising=False)
    with pytest.raises(HTTPException) as refused:
        pcr._provider_key("00000000-0000-0000-0000-0000000000aa")
    assert refused.value.status_code == 503


def test_the_routes_log_to_the_commands_logger():
    assert pcr.logger.name == "oracle.commands"


def test_the_oauth_callback_takes_no_context_dependency():
    route = next(r for r in commands_api.router.routes
                 if r.path == "/api/commands/providers/google/oauth/callback")
    assert route.dependant.dependencies == []


def test_an_agent_may_not_store_a_brokerage_provider():
    """The ownership check still refuses an agent writing a provider outside
    the self-service set, before any database work."""
    from fastapi import HTTPException
    from tenancy import Role, TenantContext

    ctx = TenantContext(tenant_id="00000000-0000-0000-0000-0000000000aa", agent_id="agent-a", role=Role.AGENT)
    provider = next(p for p in pcr._COMMAND_PROVIDERS if p not in pcr._AGENT_SELF_SERVICE_PROVIDERS)
    with pytest.raises(HTTPException) as refused:
        pcr._require_own_credential_or_broker(ctx, provider, "agent-a", action="store")
    assert refused.value.status_code == 403
    # The agent's own self-service credential is still allowed.
    pcr._require_own_credential_or_broker(ctx, "smtp", "agent-a", action="store")

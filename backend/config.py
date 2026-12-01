"""
Central configuration & startup validation for the Oracle backend.

Single source of truth for the cross-cutting, security- and portability-critical
settings. Narrowly-scoped per-module knobs may still read ``os.environ`` directly,
but three things live here so they cannot drift:

  * ``IS_DEV`` — the one definition of "are we in development", previously
    re-derived in auth.py / server.py / workflow_engine.py.
  * Portable model paths — the voice model / llama.cpp defaults used to be
    hardcoded to ``/media/ydn/...`` absolute paths that broke on any other host.
  * ``validate_or_die()`` — called from the app lifespan so a PRODUCTION boot
    fails fast (not lazily, mid-request) when a required secret is missing.

Remaining per-module ``os.environ`` reads (DB_*, STRIPE_*, SPATIAL_*, …) are
catalogued in ``ENV_VARS`` below and can be migrated onto this surface
incrementally; they are intentionally NOT force-rewired in one pass.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

log = logging.getLogger("oracle.config")

# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------
_DEV_VALUES = {"dev", "development", "local"}
_PROD_VALUES = {"prod", "production"}
ORACLE_ENV: str = os.environ.get("ORACLE_ENV", "").lower()

# "Is this a developer's machine?" — relaxes secret validation, and elsewhere
# mounts the chaos router and loosens auth. Deliberately narrow: a value must
# opt IN to being development.
IS_DEV: bool = ORACLE_ENV in _DEV_VALUES

# "Is this production?" — and it is NOT `not IS_DEV`.
#
# Those two answers are different questions with a gap between them, and the gap
# is every other value: "", "test", "staging", "ci". Using `not IS_DEV` to mean
# "production" put all of them on the production side of a safety interlock.
# Measured before this existed, the live-Stripe guard in billing.py fired only
# for ORACLE_ENV=dev|development|local, so:
#
#     ORACLE_ENV unset      -> live sk_live_* key SILENTLY ACCEPTED
#     ORACLE_ENV=test       -> live sk_live_* key SILENTLY ACCEPTED
#     ORACLE_ENV=staging    -> live sk_live_* key SILENTLY ACCEPTED
#
# with unset being the default. The guard's own message claimed it covered
# "dev/unset". It never covered unset.
#
# Anything that must be denied outside production asks THIS, so an unrecognised
# or absent value fails safe instead of inheriting production's privileges.
IS_PROD: bool = ORACLE_ENV in _PROD_VALUES

# Where the env-dictionary demo login (auth.py, ORACLE_ENABLE_DEMO_LOGINS) may
# run: a developer's machine and staging. The rule is an allowlist, so
# production — and an unset or unrecognised ORACLE_ENV, which validate_or_die
# already treats as production — refuses (ISO 27001 A.8.9, L17-14). Staging's
# demo brokerage does not need it: its logins are ordinary `users` rows
# (scripts/demo_tenant_common.py), and the rendered spec never sets the flag.
# auth.py keeps its own copy of this set (it does not import config).
DEMO_LOGIN_ENVS = frozenset(_DEV_VALUES | {"staging"})
_OFF_VALUES = frozenset({"", "0", "false", "no", "off"})


def demo_logins_requested() -> bool:
    """True when ORACLE_ENABLE_DEMO_LOGINS carries anything but an off value.

    Broader than auth.py's enable test ("1"/"true"/"yes") on purpose: a value
    such as "on" that someone meant as yes must not slip past the guard just
    because auth.py happens to ignore it today.
    """
    return os.environ.get("ORACLE_ENABLE_DEMO_LOGINS", "").strip().lower() not in _OFF_VALUES


def flag(name: str, default: bool = False) -> bool:
    """Parse a boolean env var ('1'/'true'/'yes'/'on' → True)."""
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


# What this process is for. "all" (default) is a single container running
# everything — the shape docker-compose and a one-Droplet deployment use, and
# the only shape that existed before this variable did: every existing
# deployment keeps its current behaviour with it unset.
#
# "web"/"worker" split matters only when the API scales horizontally (e.g.
# DigitalOcean App Platform's web component). The voice, reconstruction and
# video workers now queue in their own tables (claimed with SKIP LOCKED), but
# their boot recovery sweeps (which also release the recorded GPU), the video
# claim and the disposition enforcer still assume ONE background process
# (docs/worker-background-work-inventory.md, audit 30.9). The periodic
# scheduler and durable job queue (automation_jobs.py) ARE replica-safe
# (idempotency-keyed enqueue, leased claims), but "web" excludes all background
# work and "worker" runs it on a single pinned instance.
PROCESS_ROLE: str = (os.environ.get("ORACLE_PROCESS_ROLE") or "all").strip().lower()
if PROCESS_ROLE not in ("all", "web", "worker"):
    PROCESS_ROLE = "all"

#: True on every role except a horizontally-scaled web replica.
RUNS_BACKGROUND_WORK: bool = PROCESS_ROLE != "web"


# Resolve stable JWT scope values before ``auth`` is imported. Managed
# deployments already provide one of the public application origins, so they do
# not need duplicate secrets merely to mint and validate this service's tokens.
# Explicit JWT settings always win.
def _first_setting(*names: str) -> str:
    for name in names:
        value = (os.environ.get(name) or "").strip()
        if value:
            return value.rstrip("/")
    return ""


ORACLE_DOMAIN: str = _first_setting(
    "ORACLE_DOMAIN",
    "ORACLE_PUBLIC_BASE_URL",
    "ORACLE_BASE_URL",
)
JWT_ISSUER: str = _first_setting(
    "ORACLE_JWT_ISSUER",
    "ORACLE_JWT_TENANT_ISSUER",
) or ORACLE_DOMAIN
JWT_AUDIENCE: str = _first_setting(
    "ORACLE_JWT_AUDIENCE",
    "ORACLE_JWT_TENANT_AUDIENCE",
) or ORACLE_DOMAIN or JWT_ISSUER

# ``auth.py`` intentionally reads these at import time. Publishing the resolved
# non-secret values here keeps its issuer/audience pair complete when server.py
# imports this module first, while preserving explicit operator configuration.
if JWT_ISSUER:
    os.environ.setdefault("ORACLE_JWT_ISSUER", JWT_ISSUER)
if JWT_AUDIENCE:
    os.environ.setdefault("ORACLE_JWT_AUDIENCE", JWT_AUDIENCE)

# The one public origin every outbound link is built from — password resets,
# Stripe success/cancel URLs, client-portal links, command callbacks. Four
# modules each carried their own `os.getenv("ORACLE_BASE_URL",
# "http://localhost:5173")`, so a deployment that set ORACLE_DOMAIN or
# ORACLE_PUBLIC_BASE_URL but not ORACLE_BASE_URL — none of which is required in
# prod — booted cleanly and mailed real users a localhost reset link.
#
# Resolving through ORACLE_DOMAIN closes that: it already falls back
# ORACLE_DOMAIN -> ORACLE_PUBLIC_BASE_URL -> ORACLE_BASE_URL, and it is
# effectively guaranteed non-empty in production because JWT_ISSUER derives from
# it and IS required. The localhost default therefore only survives in dev.
# A function, not a constant: commands_api and auth resolved this per request,
# and freezing it at import would silently change that (and break any caller
# that sets the variable after import, which the OAuth tests legitimately do).
# Module-level consumers simply call it once at import, as they always did.
def session_cookie_samesite() -> str:
    """SameSite for the session and CSRF cookies.

    Production serves the SPA and the API from one origin (App Platform
    ingress), so "lax" costs nothing and stops the browser attaching the session
    to cross-site subresource and POST requests at all — CSRF stops depending on
    the token check alone (review WEB-6). "none" (Secure only) remains for a
    deployment that genuinely splits the frontend and API across sites.
    """
    value = (os.getenv("ORACLE_SESSION_COOKIE_SAMESITE") or "lax").strip().lower()
    return value if value in ("lax", "strict", "none") else "lax"


def public_base_url() -> str:
    """The public origin every outbound link is built from."""
    resolved = _first_setting(
        "ORACLE_DOMAIN",
        "ORACLE_PUBLIC_BASE_URL",
        "ORACLE_BASE_URL",
    )
    return (resolved or "http://localhost:5173").rstrip("/")

ENABLE_WEBHOOKS: bool = flag("ORACLE_ENABLE_WEBHOOKS", default=False)
ORACLE_FEATURE_VIDEO_STUDIO: bool = flag("ORACLE_FEATURE_VIDEO_STUDIO", default=False)


# ---------------------------------------------------------------------------
# Portable paths — env-overridable, defaulting under ORACLE_MODELS_DIR instead
# of a machine-specific absolute path.
# ---------------------------------------------------------------------------
MODELS_DIR: Path = Path(
    os.environ.get("ORACLE_MODELS_DIR", str(Path.home() / "oracle-models"))
)
QWEN_VOICE_MODEL: Path = Path(
    os.environ.get("QWEN_VOICE_MODEL", str(MODELS_DIR / "qwen2-audio-closer.gguf"))
)
LLAMA_CPP_PATH: Path = Path(
    os.environ.get("LLAMA_CPP_PATH", str(MODELS_DIR / "llama.cpp"))
)

# ---------------------------------------------------------------------------
# Startup validation
# ---------------------------------------------------------------------------
# Secrets that MUST be present outside development. (env name, feature guarded)
_REQUIRED_IN_PROD: list[tuple[str, str]] = [
    ("ORACLE_SECRET_KEY", "JWT signing"),
    ("ORACLE_ENCRYPTION_MASTER_KEY", "PII encryption (pgcrypto)"),
    ("ORACLE_JWT_ISSUER", "JWT issuer binding"),
    ("ORACLE_JWT_AUDIENCE", "JWT audience binding"),
]

_WEBHOOK_SECRETS: list[tuple[str, str]] = [
    ("ORACLE_CUSTOM_CALL_WEBHOOK_SECRET", "custom-call webhook authentication"),
]
# Required with webhooks only when the ACS experiment is acknowledged (34.7):
# otherwise turning webhooks on would force accepting ACS event loss.
_ACS_WEBHOOK_SECRETS: list[tuple[str, str]] = [
    ("ORACLE_ACS_WEBHOOK_SECRET", "ACS webhook authentication"),
]


def acs_experiment_acknowledged() -> bool:
    return os.environ.get("ORACLE_ACS_EXPERIMENTAL", "").strip() == "1"

_QWEN_REALTIME_SETTINGS: list[tuple[str, str]] = [
    ("DASHSCOPE_API_KEY", "Qwen Omni realtime authentication"),
]

_TWILIO_REALTIME_SETTINGS: list[tuple[str, str]] = [
    ("TWILIO_ACCOUNT_SID", "Twilio Media Streams account binding"),
    ("TWILIO_AUTH_TOKEN", "Twilio WebSocket signature validation"),
    ("TWILIO_FROM_NUMBER", "Twilio outbound caller ID"),
    ("ORACLE_PUBLIC_BASE_URL", "Twilio WSS endpoint routing"),
]


# ---------------------------------------------------------------------------
# Placeholder / weak-secret rejection.
#
# `validate_or_die` used to ask only `if not os.environ.get(name)`, and
# infra/terraform/secrets.tf seeds the app secret with the literal string
# "REPLACE_ME" so the ECS task definition can reference each JSON key before an
# operator fills it. "REPLACE_ME" is not empty, so it sailed through — a fresh
# production deploy would boot signing JWTs with it, encrypting PII with it,
# and, because auth.py registers ORACLE_ADMIN_ID/ORACLE_ADMIN_PASSPHRASE as a
# platform_admin login whenever both are non-empty (and terraform hardcodes a
# real ORACLE_ADMIN_ID), serving a public admin account whose password is
# "REPLACE_ME". validate_or_die then logged "Config validated for production".
#
# A secret that is present but worthless is more dangerous than one that is
# absent, because the absent one already failed the boot.
# ---------------------------------------------------------------------------
_PLACEHOLDER_SECRETS: frozenset[str] = frozenset(
    {
        "replace_me", "replaceme", "change_me", "changeme", "placeholder",
        "todo", "tbd", "xxx", "secret", "password", "passphrase", "test",
        "testing", "example", "dummy", "sample", "default", "none", "null",
        "unset", "foo", "bar", "admin", "letmein", "123456",
    }
)

# Floors, not targets. 32 chars is the usual minimum for an HS256 signing key
# and for key-derivation input; the operator passphrase reuses auth.py's own
# MIN_PASSWORD_LEN rather than inventing a second number (kept as a literal
# here because auth.py imports config, not the other way round).
_MIN_OPERATOR_PASSPHRASE_LEN = 10
_SECRETS_NEEDING_STRENGTH: list[tuple[str, str, int]] = [
    ("ORACLE_SECRET_KEY", "JWT signing", 32),
    ("ORACLE_ENCRYPTION_MASTER_KEY", "PII encryption (pgcrypto)", 32),
    ("ORACLE_ADMIN_PASSPHRASE", "platform_admin login", _MIN_OPERATOR_PASSPHRASE_LEN),
    ("ORACLE_ACS_WEBHOOK_SECRET", "ACS webhook authentication", 16),
    ("ORACLE_CUSTOM_CALL_WEBHOOK_SECRET", "custom-call webhook authentication", 16),
]


def _weak_secret_reason(value: str, min_len: int) -> str | None:
    """Why this value is unusable as a secret, or None if it is fine.

    Never returns the value itself — the reason is logged and raised, and a
    secret that leaks through its own rejection message is no better off.
    """
    stripped = value.strip()
    normalized = stripped.lower().replace("-", "_")
    if normalized in _PLACEHOLDER_SECRETS:
        return "it is a placeholder value"
    if normalized.startswith("replace_me") or normalized.startswith("change_me"):
        return "it is a placeholder value"
    if len(stripped) < min_len:
        return f"it is shorter than the {min_len}-character minimum"
    if len(set(stripped)) < 4:
        return "it repeats too few distinct characters to be a real secret"
    return None


def validate_or_die() -> None:
    """Fail the boot fast when a production deployment is missing a critical
    secret. In development, log the relaxed posture and continue."""
    # The demo-recipient allowlist is the single exception to recovery mode's
    # block on outbound texts/calls (recovery_mode.py). It is a staging/sales
    # demo tool; a production instance carrying it is a misconfiguration that
    # must stop the boot, not a warning someone reads after a client's phone
    # rings. recovery_mode also ignores it unless ORACLE_ENV is explicitly
    # non-production — this check is the loud half of the same rule.
    # Demo logins are a plaintext password in an environment dictionary, with a
    # role and tenant chosen by whoever edits the env. They belong on a
    # developer's machine or on staging, never on production (A.8.9).
    if demo_logins_requested() and ORACLE_ENV not in DEMO_LOGIN_ENVS:
        raise RuntimeError(
            "Refusing to start: ORACLE_ENABLE_DEMO_LOGINS is set while ORACLE_ENV=%r. "
            "Demo logins are allowed only in dev and staging; unset it or set it to 0."
            % (ORACLE_ENV or "(unset)")
        )
    if IS_PROD and os.environ.get("ORACLE_DEMO_RECIPIENT_ALLOWLIST", "").strip():
        raise RuntimeError(
            "Refusing to start: ORACLE_DEMO_RECIPIENT_ALLOWLIST is set on a "
            "production instance. It exists only for staging/demo instances "
            "running in recovery mode; unset it."
        )
    # Audit 34.7: the ACS EventGrid webhook acknowledges an event before its
    # handler runs (asyncio.ensure_future), so a crash after the 200 loses
    # the event. ACS is not in the deployed offering (no webhook secret in
    # the app spec, so the route answers 503). Production may enable it only
    # as an explicit, acknowledged experiment.
    # Every environment outside dev and staging (an unset or unrecognised
    # ORACLE_ENV is held to production rules, as for demo logins).
    if (ORACLE_ENV not in DEMO_LOGIN_ENVS and os.environ.get("ORACLE_ACS_WEBHOOK_SECRET", "").strip()
            and not acs_experiment_acknowledged()):
        raise RuntimeError(
            "Refusing to start: ORACLE_ACS_WEBHOOK_SECRET enables the ACS callback webhook in "
            "production, and it acknowledges events before processing them (a crash loses them). "
            "Unset it, or set ORACLE_ACS_EXPERIMENTAL=1 to accept that (audit 34.7)."
        )
    # ACS readiness check — log warnings for missing telephony config (non-fatal).
    # Skipped while ACS is switched off (owner decision D-2026-12-01-01).
    from acs_switch import acs_enabled

    _acs_missing = []
    if not os.environ.get("ACS_CONNECTION_STRING"):
        _acs_missing.append("ACS_CONNECTION_STRING")
    if not os.environ.get("ACS_FROM_NUMBER"):
        _acs_missing.append("ACS_FROM_NUMBER")
    if not os.environ.get("ORACLE_PUBLIC_BASE_URL"):
        _acs_missing.append("ORACLE_PUBLIC_BASE_URL")
    if not acs_enabled():
        pass  # ACS is off: no readiness to report
    elif _acs_missing:
        log.warning(
            "ACS phone calls are NOT operational — missing: %s",
            ", ".join(_acs_missing),
        )
    else:
        log.info("ACS telephony config is present — phone calls are operational.")

    # ORACLE_EMAIL_PROVIDER used to accept 'acs' and 'ses'; both senders were
    # removed in favour of SMTP-only. A deployment upgraded from that era and
    # still carrying the old value would otherwise only discover it on the
    # first approved email send, as a ProviderConfigurationError deep in the
    # command worker.
    email_provider = os.environ.get("ORACLE_EMAIL_PROVIDER", "smtp").strip().lower()
    if email_provider not in ("smtp",):
        log.warning(
            "ORACLE_EMAIL_PROVIDER=%r is not supported; only 'smtp' is "
            "available. Every approved email will fail until this is fixed.",
            email_provider,
        )

    if IS_DEV:
        log.warning(
            "ORACLE_ENV=%r — DEV mode; production secret validation relaxed.",
            ORACLE_ENV or "(unset)",
        )
        return
    if not os.environ.get("REDIS_URL", "").strip():
        # Not a boot failure: rate limiting is designed to run on PostgreSQL
        # without Valkey. But Plivo calls are refused without it, and a pending
        # spoken STOP blocks sends only from the container that heard it
        # (voice_opt_out; health reports outbound_opt_outs DEGRADED).
        log.warning(
            "REDIS_URL is not set: rate limits use the database, Plivo calls are refused, and a "
            "spoken opt-out still waiting to be recorded blocks sends only from the container "
            "that heard it."
        )
    enable_webhooks = flag("ORACLE_ENABLE_WEBHOOKS", default=False)
    required = list(_REQUIRED_IN_PROD)
    if enable_webhooks:
        required.extend(_WEBHOOK_SECRETS)
        if acs_experiment_acknowledged():
            required.extend(_ACS_WEBHOOK_SECRETS)
    acs_qwen_enabled = flag("ORACLE_QWEN_REALTIME_ENABLED", default=False)
    twilio_qwen_enabled = flag(
        "ORACLE_TWILIO_QWEN_REALTIME_ENABLED",
        default=False,
    )
    twilio_account_tier = os.environ.get(
        "ORACLE_TWILIO_ACCOUNT_TIER",
        "",
    ).strip().lower()
    if twilio_qwen_enabled and twilio_account_tier in {"trial", "free-trial"}:
        log.warning(
            "Twilio realtime is disabled because Voice Trial blocks the "
            "<Stream> verb; outbound CRM AI calls remain unavailable until "
            "the Twilio project is upgraded."
        )
        twilio_qwen_enabled = False
    if acs_qwen_enabled or twilio_qwen_enabled:
        required.extend(_QWEN_REALTIME_SETTINGS)
    if acs_qwen_enabled:
        required.append(
            ("ORACLE_ACS_RESOURCE_ID", "ACS signed WebSocket JWT audience")
        )
    if twilio_qwen_enabled:
        required.extend(_TWILIO_REALTIME_SETTINGS)
    if IS_PROD and os.environ.get("ORACLE_ADMIN_ID", "").strip():
        # The operator has cross-tenant power; in production it does not sign
        # in on a passphrase alone (totp.py, review AUTH-12).
        if not (os.environ.get("ORACLE_ADMIN_TOTP_SECRET", "").strip()
                or os.environ.get("ORACLE_ADMIN_OTP_EMAIL", "").strip()):
            required.append(("ORACLE_ADMIN_TOTP_SECRET or ORACLE_ADMIN_OTP_EMAIL",
                             "operator second factor"))
    if os.environ.get("ORACLE_DB_PASSWORD", "").strip():
        # Platform contexts connect as their own login (0120); a production
        # deploy without its secret would boot with no working workers.
        required.append(("ORACLE_DB_PLATFORM_PASSWORD", "platform-context database login (RLS-1)"))
    if os.environ.get("STRIPE_SECRET_KEY", "").strip():
        # Billing is live, so its webhook must be able to tell Stripe from a
        # forger. An empty secret verifies an HMAC keyed with "" (review BILL-1).
        required.append(("STRIPE_WEBHOOK_SECRET", "Stripe webhook signature verification"))
    missing = [f"{name} ({why})" for name, why in required if not os.environ.get(name)]
    if email_provider not in ("smtp",):
        missing.append(
            f"ORACLE_EMAIL_PROVIDER={email_provider!r} is unsupported "
            "(only 'smtp' is available; unset it or set it to 'smtp')"
        )
    if (
        (acs_qwen_enabled or twilio_qwen_enabled)
        and not os.environ.get("DASHSCOPE_WORKSPACE_ID")
        and not os.environ.get("DASHSCOPE_REALTIME_URL")
    ):
        missing.append(
            "DASHSCOPE_WORKSPACE_ID or DASHSCOPE_REALTIME_URL "
            "(Qwen Omni realtime workspace routing)"
        )
    if missing:
        raise RuntimeError(
            "Refusing to start: missing required production secret(s): "
            + "; ".join(missing)
        )

    # Present-but-worthless is checked separately from absent, because the two
    # failures need different words: one says "you forgot to set this", the
    # other says "what you set will not protect anything".
    weak: list[str] = []
    for name, why, min_len in _SECRETS_NEEDING_STRENGTH:
        value = os.environ.get(name, "")
        if not value:
            # Absence is the `missing` check's business. These entries are
            # optional (the operator account, the webhook secrets when webhooks
            # are off), so an unset one is not this function's complaint.
            continue
        reason = _weak_secret_reason(value, min_len)
        if reason:
            weak.append(f"{name} ({why}) — {reason}")
    if weak:
        raise RuntimeError(
            "Refusing to start: placeholder or weak production secret(s): "
            + "; ".join(weak)
        )
    log.info(
        "Config validated for production — all required settings present; webhooks=%s.",
        "enabled" if enable_webhooks else "disabled",
    )


# ---------------------------------------------------------------------------
# Catalogue of every env var the backend reads (documentation + migration map).
# Grouped by subsystem; defaults shown where the reader supplies one.
# ---------------------------------------------------------------------------
ENV_VARS: dict[str, tuple[str, ...]] = {
    "core": ("ORACLE_ENV", "ORACLE_DOMAIN", "ORACLE_SECRET_KEY", "ORACLE_ENCRYPTION_MASTER_KEY",
             "ORACLE_CORS_ORIGINS", "ORACLE_BASE_URL", "ORACLE_DEMO_TENANT_ID",
             "ORACLE_ENABLE_DEMO_LOGINS", "ORACLE_JWT_ISSUER", "ORACLE_JWT_AUDIENCE",
             "ORACLE_JWT_TENANT_ISSUER", "ORACLE_JWT_TENANT_AUDIENCE",
             "ORACLE_ADMIN_ID", "ORACLE_ADMIN_PASSPHRASE",
             # Staging/demo only: E.164 numbers recovery mode lets texts/calls
             # reach (recovery_mode.py). Refused at boot in production.
             "ORACLE_DEMO_RECIPIENT_ALLOWLIST"),
    "db": ("ORACLE_DB_HOST", "ORACLE_DB_PORT", "ORACLE_DB_NAME", "ORACLE_DB_USER",
           "ORACLE_DB_PASSWORD", "ORACLE_DB_SSLMODE", "ORACLE_DB_POOL_MIN",
           "ORACLE_DB_POOL_MAX", "ORACLE_RDS_CA_BUNDLE", "ORACLE_DB_CA_BUNDLE", "ORACLE_DB_CA_CERT",
           "ORACLE_DB_ADMIN_USER", "ORACLE_DB_ADMIN_PASSWORD",
           "ORACLE_DB_APP_PASSWORD", "ORACLE_DB_MAINTENANCE_NAME"),
    "stripe": ("STRIPE_SECRET_KEY", "STRIPE_WEBHOOK_SECRET", "STRIPE_PRICE_ID",
               "STRIPE_AUTOMATIC_TAX", "STRIPE_REQUIRE_TOS"),
    "spatial": ("SPATIAL_DEVICE", "SPATIAL_RESOLUTION", "SPATIAL_ALLOW_WEB_SCRAPE",
                "GS_PATH", "DUST3R_PATH", "ORACLE_SPLAT_DIR", "ORACLE_SPLAT_STORAGE"),
    "voice": (
        "QWEN_VOICE_MODEL", "LLAMA_CPP_PATH", "VOICE_GPU_LAYERS",
        "ORACLE_WHISPER_MODEL", "ORACLE_AUDIO_STAGING", "ORACLE_AUDIO_MAX_BYTES",
        "ORACLE_QWEN_REALTIME_ENABLED", "DASHSCOPE_API_KEY",
        "DASHSCOPE_WORKSPACE_ID", "DASHSCOPE_REGION", "DASHSCOPE_REALTIME_URL",
        "QWEN_REALTIME_MODEL", "QWEN_REALTIME_VOICE", "QWEN_REALTIME_MAX_TURNS",
        "ORACLE_ACS_RESOURCE_ID", "ORACLE_TWILIO_QWEN_REALTIME_ENABLED",
        "ORACLE_TWILIO_ACCOUNT_TIER",
    ),
    "ml": (
        "AWS_REGION", "BEDROCK_REGION", "ORACLE_AI_CHAT_PROVIDER",
        "ORACLE_FOUNDRY_PROJECT_ENDPOINT", "ORACLE_FOUNDRY_AGENT_NAME",
        "ORACLE_FOUNDRY_MODEL", "ORACLE_MARKET_AI_SUPERVISOR_ENABLED",
        "ORACLE_MARKET_AI_SUPERVISOR_MODEL",
        "ORACLE_MARKET_AI_SUPERVISOR_TIMEOUT_SECONDS", "AZURE_CLIENT_ID",
    ),
    "federal_sources": ("GOVINFO_API_KEY", "DATA_GOV_API_KEY"),
    # Coordinate backfill. Only 4.3% of 8.59M public records carried a point, so
    # the map had nothing to plot and the radius comps search could see 4% of the
    # corpus. The Census batch geocoder is keyless but intermittent, which is why
    # this runs on a schedule in small passes rather than as one long job.
    "geocode": (
        "ORACLE_GEOCODE_BACKFILL_ENABLED",   # "1" (default) enables the periodic task
        "ORACLE_GEOCODE_INTERVAL_H",         # hours between passes (default 1)
        "ORACLE_GEOCODE_BATCHES_PER_RUN",    # pages per pass, clamped 1..20 (default 4)
        "ORACLE_GEOCODE_BATCH_SIZE",         # addresses per page, clamped 100..10000 (default 2000)
        "ORACLE_GEOCODE_STATE",              # optional two-letter code to restrict a pass
    ),
    "commands": (
        "ORACLE_PUBLIC_BASE_URL", "ORACLE_EMAIL_PROVIDER",
        "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_OAUTH_REDIRECT_URI",
        "ACS_CONNECTION_STRING", "ACS_FROM_NUMBER",
        "TWILIO_ACCOUNT_SID", "TWILIO_API_KEY", "TWILIO_API_SECRET",
        "TWILIO_AUTH_TOKEN", "TWILIO_FROM_NUMBER", "ORACLE_TWILIO_TWIML_URL",
        # ORACLE_TWILIO_ACCOUNT_TIER is catalogued under "voice", which is where
        # it is read. Listing it twice made the catalogue self-contradicting
        # about which subsystem owns it.
        "ORACLE_ENABLE_WEBHOOKS", "ORACLE_ACS_WEBHOOK_SECRET", "ORACLE_ACS_EXPERIMENTAL",
        "ORACLE_CUSTOM_CALL_WEBHOOK_SECRET",
        "ORACLE_CUSTOM_CALL_API_URL", "ORACLE_CUSTOM_CALL_AUTH_TOKEN",
        "ORACLE_CUSTOM_CALL_FROM_NUMBER",
    ),
    "ops": ("ORACLE_WS_IDLE_TIMEOUT", "ORACLE_TOUR_RATE_LIMIT",
            "ORACLE_AUTHENTICATED_API_RATE_LIMIT", "ORACLE_AUDIT_SQLITE",
            "ORACLE_DISPOSITION_SWEEP_INTERVAL", "ORACLE_DANGER_ZONE_DAYS",
            "SCOUT_REGIONAL_ENABLED", "ZILLOW_COOKIE",
            "QWEN_VOICE_DEPLOYMENT", "QWEN_VOICE_NAMESPACE", "QWEN_VOICE_HPA",
            "ORACLE_CLAMD_SOCKET", "ORACLE_CLAMD_HOST", "ORACLE_CLAMD_PORT"),
    "platform_features": (
        "ORACLE_FEATURE_AUTOMATION", "ORACLE_FEATURE_MUNICIPAL_HARVESTS",
        "ORACLE_FEATURE_PREDICTIVE_INTELLIGENCE", "ORACLE_FEATURE_MARKETPLACE",
        "ORACLE_FEATURE_LOCAL_MODELS", "ORACLE_FEATURE_SPATIAL_TOURS",
        "ORACLE_FEATURE_CONTRACTS", "ORACLE_FEATURE_AI_CHAT",
        "ORACLE_FEATURE_VIDEO_STUDIO",  # Enables the Video Marketing Studio tab
        # feature_enabled() defaults these to TRUE when unset, so they must stay
        # visible to the config audit. POWER_DIALER gates outbound autodialing.
        "ORACLE_FEATURE_POWER_DIALER", "ORACLE_FEATURE_SALES_AI",
        "ORACLE_FEATURE_SMART_PLANS",
    ),
    # Customer-data lifecycle. retention_policy.py reads these through a
    # helper (the name is a variable there), so the AST scan cannot see them
    # and this catalogue is the only thing keeping them documented.
    "privacy": (
        "ORACLE_RAW_SOURCE_RETENTION_DAYS", "ORACLE_CALL_AUDIO_RETENTION_DAYS",
        "ORACLE_CALL_TRANSCRIPT_RETENTION_DAYS", "ORACLE_MESSAGE_BODY_RETENTION_DAYS",
        "ORACLE_AI_CHAT_RETENTION_DAYS", "ORACLE_CONSENT_EVIDENCE_RETENTION_DAYS",
        "ORACLE_BILLING_RECORD_RETENTION_DAYS", "ORACLE_AUDIT_RETENTION_DAYS",
        "ORACLE_EXPIRED_TOKEN_RETENTION_DAYS", "ORACLE_EXPORT_RETENTION_DAYS",
        "ORACLE_FINISHED_JOB_RETENTION_DAYS", "ORACLE_PRIVACY_RECORD_RETENTION_DAYS",
        "ORACLE_CLOSURE_GRACE_DAYS", "ORACLE_CANCELED_ACCOUNT_ERASURE_DAYS",
        "ORACLE_EXPORT_MAX_MEDIA_BYTES",
    ),
    # Dependency resilience (docs/dependency-resilience-map.md).
    "resilience": (
        "ORACLE_DB_ACQUIRE_TIMEOUT", "ORACLE_DB_LOCK_TIMEOUT", "ORACLE_WS_LISTENER_PROBE_SECONDS", "ORACLE_RECON_STALL_HOURS", "ORACLE_AI_TURN_DEADLINE_SECONDS", "ORACLE_HOSTED_TOOL_ROUNDS",
        "ORACLE_ALERT_EMAIL", "ORACLE_ALERT_EVALUATE_SECONDS", "ORACLE_ALERTS_ENABLED",
        "ORACLE_JOB_STARVATION_SECONDS",
    ),
    "video_studio": (
        "ORACLE_VIDEO_PROVIDER",         # sora | veo (default: sora)
        "ORACLE_AZURE_OPENAI_ENDPOINT",  # Sora: base endpoint (retires 2026-09-15)
        "ORACLE_SORA_DEPLOYMENT",        # Sora: deployment name (default: sora-2-estate)
        "ORACLE_VEO_PROJECT",            # Veo: billing-enabled GCP project
        "ORACLE_VEO_LOCATION",           # Veo: region (default: us-central1)
        "ORACLE_VEO_MODEL",              # Veo: model id (default: veo-3.1-generate-001)
        "ORACLE_VIDEO_MAX_IMAGES",       # Max photos per job (default: 4)
        "ORACLE_VIDEO_CLIP_SECONDS",     # Duration per clip (default: 8)
        "ORACLE_VIDEO_DAILY_QUOTA",      # Daily seconds cap per tenant (default: 120)
    ),
    # Licensed data providers. REGRID_API_TOKEN was absent from this catalogue
    # despite the module docstring claiming it lists every var the backend reads —
    # which is part of why a 30-day token could lapse unnoticed.
    "data_providers": (
        "REGRID_API_TOKEN",              # 30-day JWT; expiry is surfaced at /api/data/health
    ),
    "shared_storage": ("ORACLE_SHARED_STORAGE_DIR", "ORACLE_CONTRACT_OUTPUT_DIR"),
}

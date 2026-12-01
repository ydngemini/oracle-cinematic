"""Realtime call admission: whether a phone call's realtime AI bridge may open.

Moved verbatim out of commands_api.py (external audit 35-02, slice 6): the
budget and entitlement read every realtime bridge makes before it opens
(_realtime_refusal, T18.07 / 21.4), the per-process, per-brokerage cap on open
bridges (_realtime_call_cap, _acquire_realtime_slot, _release_realtime_slot,
T09.10), reading a call's brokerage from its provider state (_state_tenant),
the refusal logs, and moving a refused call to its refusal line
(_say_refused_and_end), with their constants.

The media WebSockets that use these moved to acs_media_routes and
carrier_media_routes (35-02 slice 9), which import them from here; commands_api
no longer re-exports them. A WebSocket resolves each one through its own module
when it runs, so a test patches that module (for example
`monkeypatch.setattr(carrier_media_routes, "_realtime_refusal", ...)`), or this
one for a direct call. Calls inside this module (for example
_acquire_realtime_slot -> _realtime_call_cap) and its state resolve here: a
test that rebinds _REALTIME_ACTIVE or _REALTIME_ADMISSION_SECONDS, or replaces
_realtime_call_cap for the slot functions, must patch this module. Those names
are not re-exported, so such a patch on commands_api raises AttributeError
instead of silently missing.

Logs go to the "oracle.commands" logger, as they did from commands_api.
"""

from __future__ import annotations

import asyncio
import logging
import os
import urllib.parse
from typing import Any, Optional

import ai_budget
import billing
from llm_gateway import SpendRefused, SpendUnavailable
from tenancy import Role, TenantContext

logger = logging.getLogger("oracle.commands")


#: How long a realtime phone bridge waits for its brokerage's AI budget to be
#: read before the call is refused as unreadable (T18.07): the caller is on
#: the line, and a read that stalls is never a pass.
_REALTIME_ADMISSION_SECONDS = 5.0
#: Who a realtime call's admission is read as: the call's brokerage, as a
#: service actor (as a phone-call reply is, ai_chat_agent._VOICE_ACTOR).
_REALTIME_ACTOR = "voice-realtime"
#: The refusal code when a lapsed subscription or a suspended/closing
#: brokerage stops a realtime bridge (21.4); logged with the provider call id.
REALTIME_NOT_ENTITLED_CODE = billing.CALL_NOT_ENTITLED_CODE          # subscription lapsed (402)
REALTIME_NOT_OPEN_CODE = billing.CALL_NOT_OPEN_CODE                  # suspended / closing / erasing (423)
REALTIME_ENTITLEMENT_UNKNOWN_CODE = billing.CALL_ENTITLEMENT_UNKNOWN_CODE


async def _realtime_refusal(tenant_id: Optional[str]) -> Optional[SpendRefused]:
    """None when a realtime phone bridge may open for the call's brokerage,
    or the refusal that stops it (T18.07).

    The bridges (qwen_omni_realtime, elevenlabs_realtime) run a hosted
    realtime model billed to the brokerage for the whole call. They report no
    per-call token usage here, so nothing holds or meters them (a stated
    limit, ai_budget.NOT_COUNTED). What they do honour is admission, read as
    a chat turn's is (ai_budget.admission): the deploy-time halt, the
    platform switch, the brokerage's pause and a cap already used up. A call
    with no brokerage, or whose budget cannot be read in time, is refused as
    unknown — never a pass."""
    if not tenant_id:
        return SpendUnavailable("unknown", ai_budget.CODES["unknown"],
                                "This call's brokerage is not known, so no model was asked.")
    ctx = TenantContext(agent_id=_REALTIME_ACTOR, tenant_id=str(tenant_id), role=Role.AGENT)
    # Entitlement first (external audit 21.4): the AI budget says nothing about
    # whether the brokerage still pays or is open. A cancelled subscription or
    # a suspended / closing brokerage whose phone routes were left active used
    # to get a paid realtime model on every inbound call. Read in the call's
    # own brokerage context (the app pool, as require_active_subscription
    # reads it) and within ONE deadline shared with the budget read, so a slow
    # database costs the caller at most _REALTIME_ADMISSION_SECONDS of silence.
    # A status that cannot be read in time is refused, never a pass.
    deadline = asyncio.get_running_loop().time() + _REALTIME_ADMISSION_SECONDS
    refused = await billing.call_entitlement_refusal(ctx, timeout=_REALTIME_ADMISSION_SECONDS)
    if refused is not None:
        return refused
    try:
        await asyncio.wait_for(ai_budget.admission(ctx),
                               timeout=max(0.0, deadline - asyncio.get_running_loop().time()))
    except SpendRefused as refused:
        return refused
    except asyncio.TimeoutError:
        logger.warning("Realtime call held: the AI budget could not be read within %.1fs",
                       _REALTIME_ADMISSION_SECONDS)
        return ai_budget.refusal("unknown", ctx)
    return None


#: Open realtime bridges per brokerage in THIS PROCESS (T09.10). Each holds a
#: hosted realtime model session billed to the brokerage for the whole call.
#: Per process only: N replicas or workers allow N x cap. This is NOT a global,
#: cluster-wide limit and must not be described as one.
_REALTIME_ACTIVE: dict[str, int] = {}
#: Owner decision 2026-11-16: the five-agent pilot gets 5 concurrent calls per
#: brokerage; 20 (one per seat) stays a configurable future limit pending real
#: capacity testing.
_REALTIME_CAP_DEFAULT = 5
#: Outside dev the cap is clamped to this ceiling (one call per seat of a
#: 20-seat brokerage), so no setting can make production effectively
#: unlimited; raising it needs a code change backed by capacity testing.
_REALTIME_CAP_CEILING = 20
_REALTIME_CAP_ENV = "ORACLE_REALTIME_MAX_CALLS_PER_BROKERAGE"


def _realtime_call_cap() -> int:
    """Concurrent realtime calls one brokerage may hold open in this process.

    A missing, malformed or negative setting falls back to the default (5).
    Outside a dev environment (config.IS_DEV) 0 ("no cap") falls back to the
    default and anything above the ceiling (20) is clamped to it, each with a
    warning: neither a typo, a copied dev setting nor a huge number makes
    production unlimited. In dev, 0 means no cap and no ceiling applies."""
    raw = os.getenv(_REALTIME_CAP_ENV, "").strip()
    try:
        value = int(raw) if raw else _REALTIME_CAP_DEFAULT
    except ValueError:
        return _REALTIME_CAP_DEFAULT
    if value < 0:
        return _REALTIME_CAP_DEFAULT
    import config

    if config.IS_DEV:
        return value
    if value == 0:
        logger.warning("%s=0 (no cap) is refused outside dev; using %d",
                       _REALTIME_CAP_ENV, _REALTIME_CAP_DEFAULT)
        return _REALTIME_CAP_DEFAULT
    if value > _REALTIME_CAP_CEILING:
        logger.warning("%s=%d exceeds the %d ceiling outside dev; using %d",
                       _REALTIME_CAP_ENV, value, _REALTIME_CAP_CEILING, _REALTIME_CAP_CEILING)
        return _REALTIME_CAP_CEILING
    return value


def _acquire_realtime_slot(tenant_id: str) -> bool:
    """Take a slot for the brokerage, or False when it is at its cap. No await
    between the check and the increment, so concurrent sockets cannot both
    pass the last slot. Per process, not cluster-wide."""
    cap = _realtime_call_cap()
    active = _REALTIME_ACTIVE.get(tenant_id, 0)
    if cap and active >= cap:
        return False
    _REALTIME_ACTIVE[tenant_id] = active + 1
    return True


def _release_realtime_slot(tenant_id: str) -> None:
    remaining = _REALTIME_ACTIVE.get(tenant_id, 0) - 1
    if remaining > 0:
        _REALTIME_ACTIVE[tenant_id] = remaining
    else:
        _REALTIME_ACTIVE.pop(tenant_id, None)


async def _state_tenant(load: Any, call_id: str) -> Optional[str]:
    """The brokerage a provider call's state names, or None when there is no
    state, it names none, or it cannot be read (unknown, not a pass)."""
    try:
        state = await load(call_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("realtime call state unreadable for its AI budget (%s)", type(exc).__name__)
        return None
    return str((state or {}).get("tenant_id") or "") or None


def _log_realtime_refused(provider_name: str, call_id: str, refused: SpendRefused) -> None:
    # The provider's call id and the code: never the caller's number.
    logger.info("Realtime bridge not opened: provider=%s call=%s code=%s",
                provider_name, call_id, refused.code)


def _log_realtime_at_cap(provider_name: str, call_id: str) -> None:
    logger.warning("Realtime bridge not opened: provider=%s call=%s reason=brokerage_call_cap cap=%d",
                   provider_name, call_id, _realtime_call_cap())


async def _say_refused_and_end(provider_name: str, call_id: str) -> None:
    """Move a call whose realtime bridge was not opened to the refusal
    document (voice_refused_markup): the caller hears VOICE_REFUSED_LINE in
    the provider's own speech, then the call hangs up. No model and no
    text-to-speech is bought for it. If the call cannot be moved (no public
    base URL, the provider's API failing), the socket still closes and the
    stream markup's own goodbye line ends the call."""
    from voice_provider import get_voice_provider

    base = os.getenv("ORACLE_PUBLIC_BASE_URL", "").strip().rstrip("/")
    parsed = urllib.parse.urlsplit(base)
    try:
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise RuntimeError("ORACLE_PUBLIC_BASE_URL is not an absolute HTTP(S) URL")
        credentials = None
        if provider_name == "twilio":
            # The account the call's own state names, whole — never the
            # platform's for a call on a brokerage's account (23.3).
            from twilio_call_handler import credentials_for_call

            credentials = await credentials_for_call(call_id)
        await get_voice_provider(provider_name).transfer_call(
            call_id, redirect_url=f"{base}/api/commands/webhooks/{provider_name}/refused",
            credentials=credentials)
    except Exception as exc:  # noqa: BLE001 — the call still ends with its stream
        logger.warning("Realtime refusal line not said on %s (%s); the stream's goodbye ends the call",
                       provider_name, type(exc).__name__)

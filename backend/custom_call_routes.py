"""The custom telephony provider webhook (moved out of commands_api in
external audit 35-02, slice 7, verbatim; no behaviour change): the route
custom_call_webhook and the brokerage lookup it spends a reply from
(_call_session_tenant).

commands_api includes this module's router where the route used to be
declared (last among its routes), so its path (/api/commands/webhooks/custom-call),
method, include_in_schema and order are unchanged. logger is still
'oracle.commands'.

Monkeypatching: the route calls _call_session_tenant, _require_webhook_secret
and tenant_tx through THIS module's globals, so a test that replaces one of
them for this route must patch custom_call_routes. _call_session_tenant is not
re-exported, so a stale patch of it on commands_api raises AttributeError.
_require_webhook_secret stays on commands_api for the ACS webhook, so a patch
of it there no longer reaches this route (the route then refuses the request,
which a test sees). tenant_tx is also still on commands_api, and a
stale patch of it there would not raise: _call_session_tenant would read
the real database, swallow the failure and answer CALL_NOT_ATTRIBUTED, so
patch custom_call_routes.tenant_tx instead. The one commands_api name the route needs,
_update_call_session, is reached through the forwarder below, which looks it
up on commands_api when called: a patch of commands_api._update_call_session
still replaces what the route calls.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Request

from db.connection import tenant_tx
from llm_gateway import SpendRefused
from tenancy import Role, TenantContext
from twilio_webhook_auth import _require_webhook_secret

logger = logging.getLogger("oracle.commands")

# No prefix and no tags of its own: commands_api.router (prefix /api/commands,
# tags ["commands"]) includes it, and its prefix and tags apply as before.
router = APIRouter()


def _update_call_session(*args: Any, **kwargs: Any) -> Any:
    """commands_api._update_call_session, looked up when called (see the module
    docstring). Imported at call time: commands_api imports this module."""
    import commands_api

    return commands_api._update_call_session(*args, **kwargs)


async def _call_session_tenant(provider_call_id: str) -> Optional[str]:
    """The brokerage a provider call belongs to (live_call_sessions), read as
    the platform exactly as _update_call_session_async reads it. None when no
    session names the call or it cannot be read — either way no brokerage's
    budget can hold the reply."""
    platform_ctx = TenantContext(
        agent_id="custom-call-webhook",
        tenant_id=os.getenv("ORACLE_PLATFORM_TENANT_ID", "00000000-0000-0000-0000-000000000000"),
        role=Role.PLATFORM_ADMIN,
    )
    try:
        async with tenant_tx(platform_ctx) as conn:
            value = await conn.fetchval(
                "SELECT tenant_id FROM live_call_sessions WHERE provider_call_id=$1 LIMIT 1",
                provider_call_id,
            )
    except Exception as exc:  # noqa: BLE001
        logger.warning("custom-call webhook: call session unreadable (%s)", type(exc).__name__)
        return None
    return str(value) if value else None


@router.post("/webhooks/custom-call", include_in_schema=False)
async def custom_call_webhook(request: Request):
    """Generic webhook for custom internet telephony providers.

    Expected payload keys:
      event / type: call status or "speech"
      call_id / callId / id
      speech / speech_text / transcript
      Responses are returned inline. Caller-selected outbound URLs are rejected.
    """
    await _require_webhook_secret(request, "ORACLE_CUSTOM_CALL_WEBHOOK_SECRET")
    payload = await request.json()
    if not isinstance(payload, dict):
        return {"accepted": False, "error": "invalid payload"}

    event = str(payload.get("event") or payload.get("type") or "").strip().lower()
    status = str(payload.get("status") or "").strip().lower()
    call_id = str(
        payload.get("call_id") or payload.get("callId") or payload.get("id") or ""
    ).strip()
    from_number = str(payload.get("from_number") or "")
    speech = str(
        payload.get("speech")
        or payload.get("speech_text")
        or payload.get("transcript")
        or ""
    ).strip()
    if payload.get("reply_url"):
        raise HTTPException(status_code=422, detail="reply_url is not supported.")

    logger.info(
        "custom-call webhook: event=%s status=%s call_id=%s", event, status, call_id
    )

    if event in {
        "call.connected",
        "connected",
        "answered",
        "inbound.connected",
        "outbound.connected",
    } or status in {"connected", "answered"}:
        if call_id:
            _update_call_session(call_id, "in-progress")

    if event in {
        "call.completed",
        "completed",
        "ended",
        "disconnected",
        "hangup",
        "failed",
    } or status in {"completed", "ended", "disconnected", "failed"}:
        if call_id:
            _update_call_session(call_id, "completed")

    if not speech:
        return {"accepted": True}

    from ai_chat_agent import VOICE_REFUSED_LINE, _generate_voice_reply

    def _refused(code: str) -> dict:
        # Said, then the call ends (T18.07): never silence, never the stall line.
        return {"call_id": call_id, "event": "reply", "text": VOICE_REFUSED_LINE,
                "tts": True, "end_call": True, "code": code}

    # The reply is spent from the brokerage the call session belongs to; a call
    # no session names cannot be held against any budget, so no model is asked.
    tenant_id = await _call_session_tenant(call_id) if call_id else None
    if not tenant_id:
        logger.info("custom-call webhook: call_id=%s has no brokerage; ending the call", call_id)
        return _refused("CALL_NOT_ATTRIBUTED")
    try:
        ai_reply = await _generate_voice_reply(from_number, speech, tenant_id=tenant_id)
    except SpendRefused as refused:
        logger.info("custom-call webhook: call_id=%s stopped by the AI budget (%s)", call_id, refused.code)
        return _refused(refused.code)
    except Exception:
        logger.exception("Custom call AI reply failed for %s", call_id)
        ai_reply = "I'm sorry, I couldn't process that. Could you try again?"

    reply_payload = {
        "call_id": call_id,
        "event": "reply",
        "text": ai_reply,
        "tts": True,
    }
    return reply_payload

"""The call event routes (moved out of commands_api in external audit 35-02,
slice 12, verbatim; no behaviour change): POST /calls/{call_session_id}/telemetry
(negotiation guidance from a live call), POST /calls/{call_session_id}/consent,
the ACS Event Grid webhook (switched off unless ORACLE_ACS_ENABLED, owner
decision D-2026-12-01-01) and the refused-call markup
(/webhooks/{provider_name}/refused), with the request models CallTelemetry and
CallConsent.

commands_api includes this module's router where the routes used to be
declared (after POST /{command_id}/reject, before the ACS media socket), so
every path, method and position is unchanged. The router has no prefix, tags
or dependencies of its own: it inherits /api/commands and the "commands" tag,
as before. require_context and require_acs_enabled are the same objects as
before (imported from tenancy and acs_switch), so the route dependencies are
identical. logger is still 'oracle.commands'.

commands_api re-exports the four route functions and the two models, so
commands_api.X is call_event_routes.X.

Monkeypatching: every module-level function the routes call is reached
through a forwarder that looks the commands_api name up when called (the
send_bookkeeping.tenant_tx pattern): tenant_tx, require_feature,
negotiation_guidance, _require_webhook_secret, _handle_incoming_acs_call and
_update_call_session (the last two stay in commands_api: custom_call_routes
forwards to _update_call_session and tests call both there). A test that
replaces commands_api.<name> therefore still changes what these routes call.
The modules the routes use (record_access, pan_redaction, sealed_text,
ws_hub, json) are the same module objects, so a patch of an attribute on them
applies wherever it is made.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from starlette.responses import Response

import pan_redaction
import record_access
import sealed_text
import ws_hub
from acs_switch import require_acs_enabled
from platform_policy import Feature
from tenancy import TenantContext, require_context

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


def negotiation_guidance(*args: Any, **kwargs: Any) -> Any:
    import commands_api

    return commands_api.negotiation_guidance(*args, **kwargs)


def _require_webhook_secret(*args: Any, **kwargs: Any) -> Any:
    import commands_api

    return commands_api._require_webhook_secret(*args, **kwargs)


def _handle_incoming_acs_call(*args: Any, **kwargs: Any) -> Any:
    import commands_api

    return commands_api._handle_incoming_acs_call(*args, **kwargs)


def _update_call_session(*args: Any, **kwargs: Any) -> Any:
    import commands_api

    return commands_api._update_call_session(*args, **kwargs)


class CallTelemetry(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    transcript_excerpt: str = Field(min_length=1, max_length=2_000)
    counter_offer: float = Field(ge=0, le=1_000_000_000)
    arv: float = Field(gt=0, le=1_000_000_000)
    rehab: float = Field(ge=0, le=1_000_000_000)
    acquisition_ratio: float = Field(default=0.70, gt=0, le=1)
    amber_tolerance: float = Field(default=0.05, ge=0, le=0.50)


class CallConsent(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    consent_recorded: bool
    consent_basis: str = Field(min_length=8, max_length=500)


@router.post("/calls/{call_session_id}/telemetry")
async def call_telemetry(
    call_session_id: str,
    body: CallTelemetry,
    ctx: TenantContext = Depends(require_context),
):
    require_feature(Feature.AUTOMATION)
    guidance = negotiation_guidance(
        counter_offer=body.counter_offer,
        arv=body.arv,
        rehab=body.rehab,
        acquisition_ratio=body.acquisition_ratio,
        amber_tolerance=body.amber_tolerance,
    )
    async with tenant_tx(ctx) as conn:
        # 0140: 404 for a call on a record the caller cannot see, 403 when it
        # is shared view-only (FOR SHARE alone would read both as missing).
        await record_access.require_linked_edit(
            conn, "live_call_sessions", call_session_id, "Call session not found.")
        call = await conn.fetchrow(
            "SELECT * FROM live_call_sessions WHERE id=$1::uuid FOR SHARE",
            call_session_id,
        )
        if not call:
            raise HTTPException(status_code=404, detail="Call session not found.")
        if not call["consent_recorded"]:
            raise HTTPException(status_code=409, detail="Consented transcription is required.")
        event = await conn.fetchrow(
            """
            INSERT INTO negotiation_events (
                tenant_id, call_session_id, event_type, transcript_excerpt, transcript_ciphertext,
                counter_offer, arv, rehab, mao, threshold, payload,
                model_version, created_by
            ) VALUES (
                $1::uuid,$2::uuid,'counter_offer',NULL,
                pgp_sym_encrypt(NULLIF($3::text,''),$11::text,'s2k-mode=1'),$4,$5,$6,$7,$8,$9::jsonb,
                'objective-negotiation-2026.07',$10
            ) RETURNING id, created_at
            """,
            ctx.tenant_id,
            call_session_id,
            # Never a card number a caller read out (PCI DSS SAQ A).
            pan_redaction.scrub(body.transcript_excerpt, "call_transcript_excerpt",
                                tenant_id=ctx.tenant_id, target_id=call_session_id),
            guidance["counter_offer"],
            body.arv,
            body.rehab,
            guidance["mao"],
            guidance["threshold"],
            json.dumps(guidance),
            ctx.agent_id,
            # Sealed at rest (0152, A01): what the caller said.
            sealed_text.key_for(ctx.tenant_id),
        )
    frame = {
        "type": "NEGOTIATION_TELEMETRY",
        "version": 1,
        "call_session_id": call_session_id,
        "event_id": event["id"],
        **guidance,
    }
    # The counter offer, ARV and MAO belong to the call's client/contact — or
    # its lead's seller client when it names neither (audit 27.1): only
    # members who may read that record receive them (C3.6, 0145).
    await ws_hub.broadcast_record(ctx.tenant_id, frame, client_id=call["client_id"],
                                  contact_id=call["contact_id"], lead_id=call["lead_id"],
                                  actor=ctx.agent_id, sensitive=True)
    return frame


@router.post("/calls/{call_session_id}/consent")
async def record_call_consent(
    call_session_id: str,
    body: CallConsent,
    ctx: TenantContext = Depends(require_context),
):
    """Record or withdraw explicit transcription consent before telemetry."""
    require_feature(Feature.AUTOMATION)
    async with tenant_tx(ctx) as conn:
        await record_access.require_linked_edit(
            conn, "live_call_sessions", call_session_id, "Call session not found.")
        call = await conn.fetchrow(
            """
            UPDATE live_call_sessions
               SET consent_recorded=$2,consent_basis=$3,
                   transcript_status=CASE WHEN $2 THEN 'active' ELSE 'complete' END,
                   ended_at=CASE WHEN $2 THEN ended_at ELSE COALESCE(ended_at,now()) END
             WHERE id=$1::uuid
            RETURNING id, client_id, contact_id, lead_id
            """,
            call_session_id,
            body.consent_recorded,
            body.consent_basis,
        )
        if not call:
            raise HTTPException(status_code=404, detail="Call session not found.")
        event = await conn.fetchrow(
            """
            INSERT INTO negotiation_events (
                tenant_id,call_session_id,event_type,payload,model_version,created_by
            ) VALUES ($1::uuid,$2::uuid,'consent',$3::jsonb,
                      'explicit-transcription-consent-2026.07',$4)
            RETURNING id,created_at
            """,
            ctx.tenant_id,
            call_session_id,
            json.dumps(
                {
                    "consent_recorded": body.consent_recorded,
                    "basis": body.consent_basis,
                }
            ),
            ctx.agent_id,
        )
    frame = {
        "type": "CALL_CONSENT",
        "version": 1,
        "call_session_id": call_session_id,
        "event_id": event["id"],
        "consent_recorded": body.consent_recorded,
    }
    await ws_hub.broadcast_record(ctx.tenant_id, frame, client_id=call["client_id"],
                                  contact_id=call["contact_id"], lead_id=call["lead_id"],
                                  actor=ctx.agent_id, sensitive=True)
    return frame


@router.post("/webhooks/acs", include_in_schema=False, dependencies=[Depends(require_acs_enabled)])
async def acs_webhook(request: Request):
    await _require_webhook_secret(request, "ORACLE_ACS_WEBHOOK_SECRET")
    body = await request.json()
    events = body if isinstance(body, list) else [body]
    for event in events:
        event_type = event.get("eventType") or event.get("type", "")
        data = event.get("data", {})
        logger.info("acs webhook: event_type=%s id=%s", event_type, event.get("id", "")[:20])

        if event_type == "Microsoft.EventGrid.SubscriptionValidationEvent":
            validation_code = data.get("validationCode", "")
            return {"validationResponse": validation_code}

        if event_type == "Microsoft.Communication.IncomingCall":
            from_number = data.get("from", {}).get("phoneNumber", {}).get("value", "")
            context = data.get("incomingCallContext", "")
            if context:
                import asyncio as _asyncio
                _asyncio.ensure_future(_handle_incoming_acs_call(context, from_number))

        elif event_type == "Microsoft.Communication.CallDisconnected":
            cid = data.get("callConnectionId", "")
            if cid:
                _update_call_session(cid, "completed")
                from acs_call_handler import cleanup_call
                await cleanup_call(cid)

        elif event_type == "Microsoft.Communication.PlayCompleted":
            cid = data.get("callConnectionId", "")
            ctx = data.get("operationContext", "")
            if cid:
                from acs_call_handler import handle_play_completed
                import asyncio as _asyncio
                _asyncio.ensure_future(handle_play_completed(cid, ctx))

        elif event_type == "Microsoft.Communication.RecognizeCompleted":
            cid = data.get("callConnectionId", "")
            speech = data.get("speechResult", {}).get("speech", "")
            if cid and speech:
                from acs_call_handler import handle_speech_recognized
                import asyncio as _asyncio
                _asyncio.ensure_future(handle_speech_recognized(cid, speech))
            elif cid:
                from acs_call_handler import handle_no_input
                import asyncio as _asyncio
                _asyncio.ensure_future(handle_no_input(cid))

        elif event_type == "Microsoft.Communication.RecognizeFailed":
            cid = data.get("callConnectionId", "")
            if cid:
                from acs_call_handler import handle_no_input
                import asyncio as _asyncio
                _asyncio.ensure_future(handle_no_input(cid))

        elif event_type == "Microsoft.Communication.CreateCallFailed":
            cid = data.get("callConnectionId", "")
            reason = data.get("resultInformation", {}).get("message", "unknown")
            logger.warning("acs webhook: CreateCallFailed cid=%s reason=%s", cid, reason)
            if cid:
                _update_call_session(cid, "failed")
                from acs_call_handler import cleanup_call
                await cleanup_call(cid)

        elif event_type == "Microsoft.Communication.CallConnected":
            cid = data.get("callConnectionId", "")
            if cid:
                _update_call_session(cid, "in-progress")
                from acs_call_handler import start_outbound_conversation
                to_number = data.get("to", {}).get("phoneNumber", {}).get("value", "")
                import asyncio as _asyncio
                _asyncio.ensure_future(start_outbound_conversation(cid, to_number))

    return {"accepted": True}


@router.post("/webhooks/{provider_name}/refused", include_in_schema=False)
async def voice_refused_markup(provider_name: str):
    """The refusal line, then a hang-up, for a call whose realtime bridge was
    not opened (T18.07, _say_refused_and_end).

    Unauthenticated, like twilio_tts_audio, and safe for the same reason: it
    reads nothing from the request and returns one fixed document to anyone —
    the sentence every refused caller hears, and <Hangup/>. It names no
    brokerage, call or number, and does nothing."""
    from ai_chat_agent import VOICE_REFUSED_LINE
    from voice_provider import get_voice_provider

    if provider_name not in {"twilio", "plivo"}:
        raise HTTPException(status_code=404, detail="Not found.")
    return Response(content=get_voice_provider(provider_name).safe_hangup_markup(VOICE_REFUSED_LINE),
                    media_type="application/xml")

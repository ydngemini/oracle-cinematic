"""The Twilio and Plivo realtime media WebSockets (moved out of commands_api
in external audit 35-02, slice 9, verbatim; no behaviour change):
twilio_qwen_media and plivo_qwen_media.

commands_api includes this module's router where the two sockets used to be
declared (after the Twilio voice routes, before the custom call webhook), so
their paths and their order are unchanged. logger is still 'oracle.commands'.

Monkeypatching: the sockets resolve the realtime admission functions
(_realtime_refusal, _acquire_realtime_slot, _say_refused_and_end, ...) and
abort_twilio_call through THIS module's globals, so a test that replaces one of
them for a socket must patch carrier_media_routes. commands_api no longer
re-exports the admission functions, so a stale patch of them there raises
AttributeError. abort_twilio_call is still imported by commands_api, as the
target of command_job_executor's forwarder (slice 11), so a stale patch of commands_api.abort_twilio_call does
not raise, but it no longer reaches the Twilio socket: patch it here.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Optional

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from command_providers import abort_twilio_call
from realtime_admission import (
    _acquire_realtime_slot,
    _log_realtime_at_cap,
    _log_realtime_refused,
    _realtime_refusal,
    _release_realtime_slot,
    _say_refused_and_end,
    _state_tenant,
)

logger = logging.getLogger("oracle.commands")

router = APIRouter()


@router.websocket("/media/twilio/{media_ref}")
async def twilio_qwen_media(websocket: WebSocket, media_ref: str):
    """Authenticate and bridge Twilio's 8 kHz mu-law stream to Qwen Omni.

    The path carries the call's opaque reference (create_twilio_media_stream_url;
    Twilio forbids a query string in <Stream url>). Before accept: reference →
    the call's state → the tokens of the account that carries it → the
    signature over this exact URL (23.2). An unknown or expired reference, or
    a bad signature, is 4403. There is no bare /media/twilio route any more:
    the realtime flag was off everywhere, so no call in flight needs it."""
    from qwen_omni_realtime import (
        QwenCallLimitReached,
        QwenRealtimeError,
        TwilioQwenRealtimeBridge,
    )
    from twilio_call_handler import (
        TwilioCallStateUnavailable,
        authenticate_twilio_media_handshake,
        authorize_twilio_media,
        credentials_for_call,
        load_twilio_call_state,
        mark_twilio_streaming,
    )

    signature = websocket.headers.get("x-twilio-signature", "")
    try:
        bound_call_sid = await asyncio.wait_for(
            authenticate_twilio_media_handshake(media_ref, signature), timeout=5.0)
    except Exception as exc:  # noqa: BLE001 - unknown is refused, never accepted
        logger.warning("Twilio media handshake could not be checked (%s)", type(exc).__name__)
        bound_call_sid = None
    if not bound_call_sid:
        await websocket.close(code=4403)
        return

    await websocket.accept()
    start_event: Optional[dict[str, Any]] = None
    try:
        for _ in range(2):
            raw_message = await asyncio.wait_for(
                websocket.receive_text(),
                timeout=5.0,
            )
            if len(raw_message) > 64 * 1024:
                await websocket.close(code=4400)
                return
            event = json.loads(raw_message)
            if isinstance(event, dict) and event.get("event") == "start":
                start_event = event
                break
    except WebSocketDisconnect:
        return
    except (asyncio.TimeoutError, TypeError, ValueError):
        await websocket.close(code=4400)
        return

    if start_event is None:
        await websocket.close(code=4400)
        return
    start = start_event.get("start")
    if not isinstance(start, dict):
        await websocket.close(code=4400)
        return
    call_sid = str(start.get("callSid") or "")
    account_sid = str(start.get("accountSid") or "")
    parameters = start.get("customParameters")
    bridge_token = (
        str(parameters.get("bridge_token") or "")
        if isinstance(parameters, dict)
        else ""
    )
    # The start frame must be for the call the handshake was resolved to: a
    # crossed reference (another call's start frame) is refused.
    if call_sid != bound_call_sid or not await authorize_twilio_media(call_sid, account_sid, bridge_token):
        await websocket.close(code=4403)
        return

    # Admitted for the call's brokerage before the model opens (T18.07).
    tenant_id = await _state_tenant(load_twilio_call_state, call_sid)
    refused = await _realtime_refusal(tenant_id)
    if refused is not None:
        _log_realtime_refused("twilio", call_sid, refused)
        await _say_refused_and_end("twilio", call_sid)
        await websocket.close(code=1000)
        return
    if not _acquire_realtime_slot(str(tenant_id)):
        _log_realtime_at_cap("twilio", call_sid)
        await _say_refused_and_end("twilio", call_sid)
        await websocket.close(code=1000)
        return

    try:
        try:
            bridge = TwilioQwenRealtimeBridge(
                websocket,
                call_sid,
                start_event,
            )
        except QwenRealtimeError:
            await websocket.close(code=4400)
            return
        await mark_twilio_streaming(call_sid)
        try:
            await bridge.run()
        except WebSocketDisconnect:
            logger.info("Twilio media socket disconnected: sid=%s", call_sid)
        except QwenCallLimitReached:
            logger.info("Qwen realtime turn limit reached: sid=%s", call_sid)
            try:
                # Hung up with the whole credential of the account carrying
                # the call, never the platform's for a brokerage's (23.3).
                hangup_credentials = await credentials_for_call(call_sid)
            except TwilioCallStateUnavailable:
                # Logged (transfer_credentials_unavailable); the socket
                # closes and the stream markup's own goodbye ends the call.
                hangup_credentials = None
            if hangup_credentials is not None:
                await abort_twilio_call(call_sid, credentials=hangup_credentials)
        except QwenRealtimeError:
            logger.exception("Twilio/Qwen realtime bridge failed: sid=%s", call_sid)
            await websocket.close(code=1011)
        except Exception:
            logger.exception("Unexpected Twilio/Qwen bridge failure: sid=%s", call_sid)
            await websocket.close(code=1011)
    finally:
        _release_realtime_slot(str(tenant_id))


@router.websocket("/media/plivo")
async def plivo_qwen_media(websocket: WebSocket):
    """Authenticate and bridge Plivo's 8 kHz mu-law stream to Qwen Omni.

    Plivo's PlivoXML <Stream> element carries only a bare WSS URL (no nested
    parameters, unlike Twilio's <Stream><Parameter>), so the bridge_token
    voice_provider.PlivoVoiceProvider.speak_and_stream_markup mints travels
    as a query parameter on the URL itself instead of inside the start
    frame. The socket must be accepted before the start frame (carrying
    Plivo's call id) can be read, so full validation completes just after
    accept rather than before it — the token is still call-id-bound and
    single-use-short-lived, so a stolen token cannot be replayed against a
    different call.
    """
    from qwen_omni_realtime import (
        PlivoQwenRealtimeBridge,
        QwenCallLimitReached,
        QwenRealtimeError,
    )
    from plivo_call_handler import authorize_plivo_media, load_plivo_call_state, mark_plivo_streaming

    bridge_token = websocket.query_params.get("bridge_token", "")
    if not bridge_token:
        await websocket.close(code=4403)
        return

    await websocket.accept()
    start_event: Optional[dict[str, Any]] = None
    try:
        for _ in range(2):
            raw_message = await asyncio.wait_for(
                websocket.receive_text(),
                timeout=5.0,
            )
            if len(raw_message) > 64 * 1024:
                await websocket.close(code=4400)
                return
            event = json.loads(raw_message)
            if isinstance(event, dict) and event.get("event") == "start":
                start_event = event
                break
    except WebSocketDisconnect:
        return
    except (asyncio.TimeoutError, TypeError, ValueError):
        await websocket.close(code=4400)
        return

    if start_event is None:
        await websocket.close(code=4400)
        return
    start = start_event.get("start")
    if not isinstance(start, dict):
        await websocket.close(code=4400)
        return
    call_uuid = str(start.get("callId") or "")
    if not await authorize_plivo_media(call_uuid, bridge_token):
        await websocket.close(code=4403)
        return

    # Admitted for the call's brokerage before either model opens (T18.07).
    tenant_id = await _state_tenant(load_plivo_call_state, call_uuid)
    refused = await _realtime_refusal(tenant_id)
    if refused is not None:
        _log_realtime_refused("plivo", call_uuid, refused)
        await _say_refused_and_end("plivo", call_uuid)
        await websocket.close(code=1000)
        return
    from elevenlabs_realtime import (
        ElevenLabsCallLimitReached,
        ElevenLabsRealtimeError,
        PlivoElevenLabsBridge,
        realtime_provider,
    )

    use_elevenlabs = realtime_provider() == "elevenlabs"
    # Taken last, immediately before the try/finally that releases it: nothing
    # between acquire and release can raise outside that block.
    if not _acquire_realtime_slot(str(tenant_id)):
        _log_realtime_at_cap("plivo", call_uuid)
        await _say_refused_and_end("plivo", call_uuid)
        await websocket.close(code=1000)
        return
    try:
        try:
            bridge = (PlivoElevenLabsBridge(websocket, call_uuid, start_event) if use_elevenlabs
                      else PlivoQwenRealtimeBridge(websocket, call_uuid, start_event))
        except (QwenRealtimeError, ElevenLabsRealtimeError):
            await websocket.close(code=4400)
            return
        await mark_plivo_streaming(call_uuid)
        try:
            await bridge.run()
        except WebSocketDisconnect:
            logger.info("Plivo media socket disconnected: uuid=%s", call_uuid)
        except (QwenCallLimitReached, ElevenLabsCallLimitReached) as exc:
            # A spoken opt-out (L09-05) is a limit subclass: same hang-up.
            logger.info("Realtime call ended (%s): uuid=%s",
                        "callee opted out" if "opt" in type(exc).__name__.lower() else "turn limit", call_uuid)
            from voice_provider import get_voice_provider

            await get_voice_provider("plivo").abort_call(call_uuid)
        except (QwenRealtimeError, ElevenLabsRealtimeError):
            logger.exception("Plivo realtime bridge failed (%s): uuid=%s",
                             "elevenlabs" if use_elevenlabs else "qwen", call_uuid)
            await websocket.close(code=1011)
        except Exception:
            logger.exception("Unexpected Plivo/Qwen bridge failure: uuid=%s", call_uuid)
            await websocket.close(code=1011)
    finally:
        _release_realtime_slot(str(tenant_id))

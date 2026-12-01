"""The ACS realtime media WebSocket (moved out of commands_api in external
audit 35-02, slice 9, verbatim; no behaviour change): acs_qwen_media and the
bridge it runs for an admitted call, _acs_qwen_media_bridge.

commands_api includes this module's router where /media/acs used to be
declared, so its path and its order are unchanged. The Twilio and Plivo
sockets were declared later (after the Twilio voice routes) and moved to
carrier_media_routes. logger is still 'oracle.commands'.

Monkeypatching: the socket resolves the realtime admission functions
(_realtime_refusal, _acquire_realtime_slot, ...) and _acs_qwen_media_bridge
through THIS module's globals, so a test that replaces one of them for this
socket must patch acs_media_routes. commands_api no longer re-exports the
admission functions, so a stale patch of them there raises AttributeError. The
one commands_api name the socket needs, _run_sync_in_executor, is reached
through the forwarder below, which looks it up on commands_api when called: a
patch of commands_api._run_sync_in_executor still applies here.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from acs_switch import DISABLED_CLOSE_CODE, acs_enabled

from realtime_admission import (
    _acquire_realtime_slot,
    _log_realtime_at_cap,
    _log_realtime_refused,
    _realtime_refusal,
    _release_realtime_slot,
)

logger = logging.getLogger("oracle.commands")

router = APIRouter()


async def _run_sync_in_executor(*args, **kwargs):
    """commands_api._run_sync_in_executor, looked up when called (see the
    module docstring)."""
    import commands_api

    return await commands_api._run_sync_in_executor(*args, **kwargs)


@router.websocket("/media/acs")
async def acs_qwen_media(websocket: WebSocket):
    """Authenticated bidirectional ACS PCM stream bridged to Qwen Omni.

    Admitted for the call's brokerage before the bridge opens (T18.07): a
    call it cannot spend on hears the refusal line and ends.

    Off unless ORACLE_ACS_ENABLED (owner decision D-2026-12-01-01, acs_switch):
    closed 4404 before a header is read or a token verified."""
    if not acs_enabled():
        await websocket.close(code=DISABLED_CLOSE_CODE)
        return
    from qwen_omni_realtime import (
        QwenCallLimitReached,
        QwenOmniRealtimeBridge,
        QwenRealtimeError,
        verify_acs_websocket_jwt,
    )

    authorization = websocket.headers.get("authorization", "")
    is_authentic = await _run_sync_in_executor(
        verify_acs_websocket_jwt,
        authorization,
        timeout_seconds=5.0,
    )
    if not is_authentic:
        await websocket.close(code=4403)
        return

    call_connection_id = websocket.headers.get("x-ms-call-connection-id", "").strip()
    if not call_connection_id:
        await websocket.close(code=4400)
        return
    from acs_call_handler import authorize_qwen_media_call, call_tenant, refuse_qwen_media

    if not await authorize_qwen_media_call(call_connection_id):
        await websocket.close(code=4403)
        return

    tenant_id = await call_tenant(call_connection_id)
    refused = await _realtime_refusal(tenant_id)
    at_cap = refused is None and not _acquire_realtime_slot(str(tenant_id))
    if refused is not None or at_cap:
        if at_cap:
            _log_realtime_at_cap("acs", call_connection_id)
        else:
            _log_realtime_refused("acs", call_connection_id, refused)
        try:
            await refuse_qwen_media(call_connection_id)
        except Exception as exc:  # noqa: BLE001 — the bridge stays closed either way
            logger.warning("ACS refused call could not be ended (%s): cid=%s",
                           type(exc).__name__, call_connection_id)
        await websocket.close(code=1000)
        return

    try:
        await _acs_qwen_media_bridge(websocket, call_connection_id, QwenOmniRealtimeBridge,
                                     QwenCallLimitReached, QwenRealtimeError)
    finally:
        _release_realtime_slot(str(tenant_id))


async def _acs_qwen_media_bridge(websocket: WebSocket, call_connection_id: str,
                                 QwenOmniRealtimeBridge, QwenCallLimitReached,
                                 QwenRealtimeError) -> None:
    """The admitted ACS call's bridge; the caller holds its realtime slot."""
    await websocket.accept()
    bridge = QwenOmniRealtimeBridge(websocket, call_connection_id)
    try:
        await bridge.run()
    except WebSocketDisconnect:
        logger.info("ACS media socket disconnected: cid=%s", call_connection_id)
    except QwenCallLimitReached:
        logger.info("Qwen realtime turn limit reached: cid=%s", call_connection_id)
        from acs_call_handler import end_qwen_call

        await end_qwen_call(call_connection_id)
    except QwenRealtimeError:
        logger.exception("Qwen realtime bridge failed: cid=%s", call_connection_id)
        from acs_call_handler import fallback_from_qwen_media

        await fallback_from_qwen_media(call_connection_id)
    except Exception:
        logger.exception(
            "Unexpected ACS/Qwen media bridge failure: cid=%s",
            call_connection_id,
        )
        from acs_call_handler import fallback_from_qwen_media

        await fallback_from_qwen_media(call_connection_id)

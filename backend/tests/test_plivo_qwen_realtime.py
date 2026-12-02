"""PlivoQwenRealtimeBridge — audio format adapter and handshake validation.

Mirrors test_twilio_qwen_realtime.py's audio-conversion tests for Plivo's
wire format: inbound is 8 kHz mono G.711 mu-law (same as Twilio), but
OUTBOUND is 8 kHz mono LINEAR PCM (Plivo's playAudio default), not mu-law —
that asymmetry is the one real difference from Twilio's bridge and the
easiest place a copy-paste port would get wrong.
"""

from __future__ import annotations

import asyncio
import audioop
import base64
import json

import pytest

import plivo_call_handler
import qwen_omni_realtime
from qwen_omni_realtime import (
    PlivoQwenRealtimeBridge,
    QwenRealtimeSettings,
    plivo_checkpoint_frame,
    plivo_clear_audio_frame,
    plivo_play_audio_frame,
)

CALL_UUID = "612ec2a1-d33c-11e8-816c-0630a5643bb6"
STREAM_ID = "788ec2a1-d33c-11e8-816c-0630a5643bb7"


def _start_event() -> dict:
    return {
        "event": "start",
        "streamId": STREAM_ID,
        "start": {
            "callId": CALL_UUID,
            "streamId": STREAM_ID,
            "accountId": "MA" + "a" * 18,
            "tracks": ["inbound"],
            "mediaFormat": {"encoding": "audio/x-mulaw", "sampleRate": 8000},
        },
    }


class _BridgeWebSocket:
    def __init__(self, messages=None):
        self.messages = list(messages or [])
        self.sent = []

    async def receive_text(self):
        return self.messages.pop(0)

    async def send_json(self, payload):
        self.sent.append(payload)


def test_plivo_wire_frames_match_audio_streaming_contract():
    assert plivo_play_audio_frame(STREAM_ID, "YWJj") == {
        "event": "playAudio",
        "streamId": STREAM_ID,
        "media": {"contentType": "audio/x-l16", "sampleRate": 8000, "payload": "YWJj"},
    }
    assert plivo_clear_audio_frame(STREAM_ID) == {"event": "clearAudio", "streamId": STREAM_ID}
    assert plivo_checkpoint_frame(STREAM_ID, "response-1") == {
        "event": "checkpoint",
        "streamId": STREAM_ID,
        "name": "response-1",
    }


def test_plivo_inbound_audio_is_mulaw_decoded_and_upsampled():
    pcm_8k = (b"\x00\x00\x10\x00\xf0\xff\x00\x00") * 40
    mulaw_8k = audioop.lin2ulaw(pcm_8k, 2)
    media_event = {
        "event": "media",
        "streamId": STREAM_ID,
        "media": {"track": "inbound", "payload": base64.b64encode(mulaw_8k).decode("ascii")},
    }
    websocket = _BridgeWebSocket([json.dumps(media_event), json.dumps({"event": "stop"})])
    settings = QwenRealtimeSettings(api_key="secret", workspace_id="workspace")
    bridge = PlivoQwenRealtimeBridge(websocket, CALL_UUID, _start_event(), settings=settings)

    sent_to_qwen = []

    async def fake_send_qwen(event):
        sent_to_qwen.append(event)

    bridge._send_qwen = fake_send_qwen
    asyncio.run(bridge._acs_to_qwen())

    assert sent_to_qwen[0]["type"] == "input_audio_buffer.append"
    pcm_16k = base64.b64decode(sent_to_qwen[0]["audio"])
    assert len(pcm_16k) > len(pcm_8k)


def test_plivo_outbound_audio_is_linear_pcm_not_mulaw():
    """The one real gotcha: Plivo's playAudio default is linear PCM, so the
    outbound leg must NOT mu-law-encode — unlike Twilio's bridge, which does.
    """
    websocket = _BridgeWebSocket()
    settings = QwenRealtimeSettings(api_key="secret", workspace_id="workspace")
    bridge = PlivoQwenRealtimeBridge(websocket, CALL_UUID, _start_event(), settings=settings)

    pcm_24k = (b"\x00\x00\x20\x00\xe0\xff\x00\x00") * 120
    asyncio.run(bridge._send_provider_audio(pcm_24k))

    outbound = websocket.sent[-1]
    assert outbound["event"] == "playAudio"
    assert outbound["media"]["contentType"] == "audio/x-l16"
    payload = base64.b64decode(outbound["media"]["payload"])
    # A mu-law-encoded frame would be half this length (1 byte/sample vs 2).
    pcm_8k_expected, _ = audioop.ratecv(pcm_24k, 2, 1, 24000, 8000, None)
    assert len(payload) == len(pcm_8k_expected)


def test_plivo_clear_and_checkpoint_frames():
    websocket = _BridgeWebSocket()
    settings = QwenRealtimeSettings(api_key="secret", workspace_id="workspace")
    bridge = PlivoQwenRealtimeBridge(websocket, CALL_UUID, _start_event(), settings=settings)

    asyncio.run(bridge._clear_provider_audio())
    asyncio.run(bridge._mark_response_complete())
    assert websocket.sent[-2] == plivo_clear_audio_frame(STREAM_ID)
    assert websocket.sent[-1]["event"] == "checkpoint"


def test_plivo_bridge_rejects_wrong_media_format():
    event = _start_event()
    event["start"]["mediaFormat"]["sampleRate"] = 16000
    settings = QwenRealtimeSettings(api_key="secret", workspace_id="workspace")
    with pytest.raises(qwen_omni_realtime.QwenRealtimeError, match="8 kHz"):
        PlivoQwenRealtimeBridge(_BridgeWebSocket(), CALL_UUID, event, settings=settings)


def test_plivo_bridge_rejects_missing_stream_id():
    event = _start_event()
    del event["start"]["streamId"]
    del event["streamId"]
    settings = QwenRealtimeSettings(api_key="secret", workspace_id="workspace")
    with pytest.raises(qwen_omni_realtime.QwenRealtimeError):
        PlivoQwenRealtimeBridge(_BridgeWebSocket(), CALL_UUID, event, settings=settings)


# ── bridge token: call-bound, short-lived, self-issued ──────────────────


def test_plivo_bridge_token_is_call_bound_and_expires(monkeypatch):
    monkeypatch.setenv("ORACLE_ENCRYPTION_MASTER_KEY", "test-master-key")
    token = plivo_call_handler.create_plivo_bridge_token(CALL_UUID, now=1_000)
    assert plivo_call_handler.verify_plivo_bridge_token(token, CALL_UUID, now=1_010)
    assert not plivo_call_handler.verify_plivo_bridge_token(
        token, "788ec2a1-d33c-11e8-816c-0630a5643bb7", now=1_010
    )
    assert not plivo_call_handler.verify_plivo_bridge_token(token, CALL_UUID, now=100_000)


def test_plivo_bridge_token_rejects_malformed_call_uuid(monkeypatch):
    monkeypatch.setenv("ORACLE_ENCRYPTION_MASTER_KEY", "test-master-key")
    with pytest.raises(ValueError):
        plivo_call_handler.create_plivo_bridge_token("not-a-uuid")


def test_realtime_failure_mid_call_hands_inbound_plivo_caller_to_agent(monkeypatch):
    import inbound_voice

    bridge = PlivoQwenRealtimeBridge(_BridgeWebSocket(), CALL_UUID, _start_event(),
                                     settings=QwenRealtimeSettings(api_key="secret", workspace_id="ws"))
    redirects = []

    async def state(_uuid, **_kw):
        return {"direction": "inbound"}

    async def noop(*_a, **_kw):
        return None

    async def session_fails(self):
        raise qwen_omni_realtime.QwenRealtimeError("realtime provider dropped the stream")

    async def redirect(reason="caller_request"):
        redirects.append(reason)

    monkeypatch.setattr(plivo_call_handler, "load_plivo_call_state", state)
    monkeypatch.setattr(inbound_voice, "mark_inbound_streaming", noop)
    monkeypatch.setattr(inbound_voice, "finalize_inbound_voice_call", noop)
    monkeypatch.setattr(qwen_omni_realtime.QwenOmniRealtimeBridge, "run", session_fails)
    monkeypatch.setattr(bridge, "_redirect_to_agent", redirect)
    with pytest.raises(qwen_omni_realtime.QwenRealtimeError):
        asyncio.run(bridge.run())
    assert redirects == ["ai_unavailable"]


# ── The approved reason reaches the Qwen engine (audit 34.3) ───────────────

BRIEFING = "Ana asked about 12 Elm St; ask if she would like a showing this week."


def _bridge_with_state(state):
    bridge = PlivoQwenRealtimeBridge(_BridgeWebSocket(), CALL_UUID, _start_event(),
                                     settings=QwenRealtimeSettings(api_key="secret", workspace_id="ws"))
    bridge._call_state = state
    return bridge


def test_an_outbound_qwen_call_knows_its_approved_reason():
    instructions = _bridge_with_state({"direction": "outbound", "briefing": BRIEFING})._session_instructions()
    assert BRIEFING in instructions
    assert "do not add to it" in instructions and "beyond what the reason above states" in instructions


def test_an_outbound_qwen_call_without_a_briefing_stays_generic():
    instructions = _bridge_with_state({"direction": "outbound"})._session_instructions()
    assert instructions == qwen_omni_realtime._system_instructions()


def test_an_inbound_call_never_carries_an_outbound_briefing(monkeypatch):
    import inbound_voice

    monkeypatch.setattr(inbound_voice, "build_inbound_intake_instructions", lambda state: "INBOUND")
    assert _bridge_with_state({"direction": "inbound", "briefing": BRIEFING})._session_instructions() == "INBOUND"


def test_both_engines_use_the_same_briefing_contract():
    import call_briefing
    import elevenlabs_realtime

    state = {"direction": "outbound", "briefing": BRIEFING + " " + "x" * 1000}
    eleven, _first = elevenlabs_realtime.outbound_instructions("BASE", state)
    qwen = _bridge_with_state(state)._session_instructions()
    addendum = call_briefing.briefing_instructions(state)
    assert addendum in eleven and addendum in qwen
    assert len(call_briefing.approved_briefing(state)) == call_briefing.BRIEFING_MAX_CHARS


def test_the_briefing_comes_from_every_approved_field_not_only_reason():
    """34.3 review: a typed command writes objective / property, never `reason`;
    openings and scripts in the agent's own voice are never passed."""
    import call_briefing

    typed = {"opening": "Hi Ana, this is Sam Lee from Lockwood Realty.", "objective": "Call Ana about 12 Elm St",
             "property_address": "12 Elm St, Dover DE", "agent_phone": "+13025550100",
             "script": "Hi Ana, this is Sam Lee from Lockwood Realty."}
    briefing = call_briefing.briefing_from_draft(typed, on_behalf_of="Sam Lee of Lockwood Realty")
    assert "Request: Call Ana about 12 Elm St" in briefing and "Property: 12 Elm St, Dover DE" in briefing
    assert "Calling on behalf of: Sam Lee of Lockwood Realty" in briefing
    assert "this is Sam Lee" not in briefing, "the AI never speaks as the agent"
    assert "+13025550100" not in briefing
    assert call_briefing.briefing_from_draft({"reason": "She asked for a callback"}) == "She asked for a callback"
    assert call_briefing.briefing_from_draft({"script": "Hi, is this Ana? This is Sam."}, on_behalf_of="Sam") == ""
    assert len(call_briefing.briefing_from_draft({"reason": "x" * 2000})) == call_briefing.BRIEFING_MAX_CHARS


def test_the_assistant_never_speaks_as_the_agent():
    import call_briefing

    rules = call_briefing.briefing_instructions({"briefing": "a showing"})
    assert "never say you are the agent" in rules and "on their behalf" in rules


def test_both_engines_say_they_cannot_book():
    import call_briefing

    assert "cannot book or hold times" in call_briefing.briefing_instructions({"briefing": "a showing"})


def test_the_plivo_call_is_placed_with_the_draft_briefing():
    import inspect

    import command_job_executor  # the command executor (35-02 slice 11)

    source = inspect.getsource(command_job_executor)
    assert "briefing=briefing_from_draft(draft, on_behalf_of=on_behalf_of)" in source
    assert 'briefing=str(draft.get("reason")' not in source


def test_the_on_behalf_line_survives_a_long_reason():
    import call_briefing

    briefing = call_briefing.briefing_from_draft({"reason": "y" * 2000}, on_behalf_of="Sam Lee of Lockwood Realty")
    assert briefing.startswith("Calling on behalf of: Sam Lee of Lockwood Realty")
    assert len(briefing) == call_briefing.BRIEFING_MAX_CHARS


def test_the_on_behalf_name_is_never_the_login():
    import call_briefing

    assert call_briefing.on_behalf_of({"name": "Sam Lee", "brokerage": "Lockwood Realty"}, "sam@x.test") == \
        "Sam Lee of Lockwood Realty"
    assert call_briefing.on_behalf_of({"name": "sam@x.test", "brokerage": "Lockwood Realty"}, "SAM@x.test") == \
        "Lockwood Realty"
    assert call_briefing.on_behalf_of({"name": "Sam <sam@x.test>", "brokerage": ""}, "other") == ""
    assert call_briefing.on_behalf_of({}, "sam@x.test") == ""

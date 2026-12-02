"""ElevenLabs Agents as the live voice on Plivo calls (elevenlabs_realtime.py)."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import elevenlabs_realtime as el  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
SETTINGS = el.ElevenLabsSettings(api_key="k", agent_id="agent_1")
START = {"event": "start", "start": {"streamId": "s-1", "callId": "c-1",
                                     "mediaFormat": {"encoding": "audio/x-mulaw", "sampleRate": 8000}}}


class FakePlivo:
    def __init__(self, frames):
        self.frames = list(frames)
        self.sent = []

    async def receive_text(self):
        if self.frames:
            return json.dumps(self.frames.pop(0))
        await asyncio.sleep(3600)

    async def send_json(self, data):
        self.sent.append(data)


class FakeAgent:
    def __init__(self, events, plivo_done):
        self.events = list(events)
        self.sent = []
        self.plivo_done = plivo_done
        self.drained = asyncio.Event()

    async def send(self, raw):
        self.sent.append(json.loads(raw))

    def __aiter__(self):
        return self

    async def __anext__(self):
        if self.events:
            await asyncio.sleep(0)
            return json.dumps(self.events.pop(0))
        # Let the bridge finish handling the last event before the caller hangs up.
        await asyncio.sleep(0.05)
        self.drained.set()
        await self.plivo_done.wait()
        raise StopAsyncIteration


class Connect:
    def __init__(self, agent):
        self.agent = agent
        self.url = None

    def __call__(self, url, **kwargs):
        self.url = url
        agent = self.agent

        class _Ctx:
            async def __aenter__(self_inner):
                return agent

            async def __aexit__(self_inner, *exc):
                return False

        return _Ctx()


def _run(monkeypatch, plivo_frames, agent_events, state=None):
    import plivo_call_handler

    async def fake_state(uuid, **_kw):
        return state if state is not None else {"direction": "outbound",
                                                 "briefing": "Sarah is a strong match for 123 Main Street."}

    monkeypatch.setattr(plivo_call_handler, "load_plivo_call_state", fake_state)

    async def signed(_settings):
        return "wss://signed.example/conv"

    async def scenario():
        done = asyncio.Event()
        plivo = FakePlivo(plivo_frames)
        agent = FakeAgent(agent_events, done)
        original = plivo.receive_text

        async def receive_text():
            if plivo.frames:
                return await original()
            await agent.drained.wait()   # the caller hangs up only after the agent's script
            done.set()
            return json.dumps({"event": "stop"})

        plivo.receive_text = receive_text
        connect = Connect(agent)
        bridge = el.PlivoElevenLabsBridge(plivo, "c-1", START, SETTINGS, connect=connect, signed_url=signed)
        await asyncio.wait_for(bridge.run(), 5)
        return plivo, agent, connect, bridge

    return asyncio.run(scenario())


def test_the_call_relays_audio_both_ways_untouched(monkeypatch):
    plivo, agent, connect, bridge = _run(
        monkeypatch,
        [{"event": "media", "streamId": "s-1", "media": {"payload": "AAEC"}},
         {"event": "media", "streamId": "other", "media": {"payload": "IGNORED"}}],
        [{"type": "conversation_initiation_metadata", "conversation_initiation_metadata_event": {
            "conversation_id": "conv-1", "agent_output_audio_format": "ulaw_8000",
            "user_input_audio_format": "ulaw_8000"}},
         {"type": "audio", "audio_event": {"audio_base_64": "f39/", "event_id": 1}},
         {"type": "interruption", "interruption_event": {"event_id": 2}},
         {"type": "ping", "ping_event": {"event_id": 7, "ping_ms": 40}}])
    assert connect.url == "wss://signed.example/conv", "a signed URL, never the API key"
    first = agent.sent[0]
    assert first["type"] == "conversation_initiation_client_data"
    override = first["conversation_config_override"]["agent"]
    assert "123 Main Street" in override["prompt"]["prompt"], "the call's own briefing"
    assert "AI" in override["prompt"]["prompt"] or "automated" in override["prompt"]["prompt"]
    assert override["first_message"]
    assert {"user_audio_chunk": "AAEC"} in agent.sent
    assert {"user_audio_chunk": "IGNORED"} not in agent.sent, "only this call's stream"
    assert {"type": "pong", "event_id": 7} in agent.sent
    assert el.plivo_mulaw_play_frame("s-1", "f39/") in plivo.sent
    assert {"event": "clearAudio", "streamId": "s-1"} in plivo.sent
    assert bridge.conversation_id == "conv-1"


def test_an_agent_with_the_wrong_audio_format_is_refused(monkeypatch):
    with pytest.raises(el.ElevenLabsRealtimeError, match="ulaw_8000"):
        _run(monkeypatch, [], [{"type": "conversation_initiation_metadata",
                                "conversation_initiation_metadata_event": {
                                    "agent_output_audio_format": "pcm_16000",
                                    "user_input_audio_format": "ulaw_8000"}}])


def test_the_caller_turn_limit_ends_the_session(monkeypatch):
    monkeypatch.setenv("QWEN_REALTIME_MAX_TURNS", "2")
    with pytest.raises(el.ElevenLabsCallLimitReached):
        _run(monkeypatch, [], [
            {"type": "user_transcript", "user_transcription_event": {"user_transcript": "hello"}},
            {"type": "user_transcript", "user_transcription_event": {"user_transcript": "yes"}}])


def test_outbound_transcripts_are_not_kept(monkeypatch):
    _, _, _, bridge = _run(monkeypatch, [], [
        {"type": "user_transcript", "user_transcription_event": {"user_transcript": "my private words"}}])
    assert bridge._transcript == [], "live-transcription consent is pending for outbound calls"


def test_a_call_without_a_briefing_gets_the_base_rules_and_no_opening_line():
    prompt, first = el.outbound_instructions("BASE", {})
    assert prompt.startswith("BASE") and first is None


@pytest.mark.parametrize("state", [{}, {"briefing": "Sarah may like 123 Main Street."}])
def test_the_agent_may_claim_a_note_only_after_consent_and_the_tool(state):
    # Call #5: it said "I have noted down that you are interested in a
    # waterfront property" while nothing kept a word.
    prompt, _ = el.outbound_instructions("BASE", state)
    assert el.TOOL_NOTE_CONSENT in prompt and el.TOOL_SAVE_NOTE in prompt
    assert "only after the tool confirms" in prompt
    assert "never say you have noted something" in prompt
    assert "tell them you couldn't save that note" in prompt, "a failed save is said out loud (RUN-03)"
    assert "confirm a time" not in prompt and "cannot book" in prompt


def _tool(name, call_id, **params):
    return {"type": "client_tool_call",
            "client_tool_call": {"tool_name": name, "tool_call_id": call_id, "parameters": params}}


def _results(agent):
    return {m["tool_call_id"]: m for m in agent.sent if m.get("type") == "client_tool_result"}


@pytest.fixture
def notes_backend(monkeypatch):
    return install_notes_backend(monkeypatch)


def install_notes_backend(monkeypatch):
    """commands_api's note writes, in memory. `saved` holds what a committed
    save_call_note wrote (34.4 / RUN-03: each note as it is taken); set
    `fail` to make that many writes raise before committing, or
    `fail_after_commit` to make them commit and then raise (a lost ack).
    A retry is the same tool call id with the same text, as in the database.
    A recorded "no" deletes what the call saved."""
    import commands_api

    seen = {"consent": [], "delivered": [], "saved": [], "tool_ids": [], "unsaved": [],
            "fail": 0, "fail_after_commit": 0, "status": "saved", "calls": 0}

    async def consent(ref, granted):
        seen["consent"].append((ref, granted))
        found = seen.get("session_exists", True)
        if found and not granted:
            seen["saved"] = [(r, n) for r, n in seen["saved"] if r != ref]
        return found

    async def save(ref, note, *, tool_call_id="", conversation_id=""):
        seen["calls"] += 1
        if seen["fail"]:
            seen["fail"] -= 1
            raise RuntimeError("database unavailable")
        if seen["status"] != "saved":
            return commands_api.CallNoteWrite(seen["status"])
        if tool_call_id and (tool_call_id, note) in seen["tool_ids"]:
            return commands_api.CallNoteWrite("duplicate", "note-1", len(seen["saved"]))
        seen["tool_ids"].append((tool_call_id, note))
        seen["saved"].append((ref, note))
        if seen["fail_after_commit"]:
            seen["fail_after_commit"] -= 1
            raise ConnectionResetError("the commit's answer was lost")
        return commands_api.CallNoteWrite("saved", "note-1", len(seen["saved"]))

    async def deliver(ref, notes, conversation_id="", *, unsaved=0):
        seen["delivered"].append((ref, list(notes)))
        seen["unsaved"].append(unsaved)
        return None

    monkeypatch.setattr(commands_api, "record_call_note_consent", consent)
    monkeypatch.setattr(commands_api, "save_call_note", save)
    monkeypatch.setattr(commands_api, "deliver_call_notes", deliver)
    return seen


def test_notes_taken_after_a_yes_reach_the_agent(monkeypatch, notes_backend):
    state = {"direction": "outbound", "reference": "ref-1", "briefing": "123 Main Street."}
    _, agent, _, bridge = _run(monkeypatch, [], [
        _tool(el.TOOL_NOTE_CONSENT, "t1", granted=True),
        _tool(el.TOOL_SAVE_NOTE, "t2", note="Prefers afternoon showings"),
        _tool(el.TOOL_SAVE_NOTE, "t3", note="Would love waterfront or a pond in the backyard"),
    ], state=state)
    results = _results(agent)
    assert [results[t]["is_error"] for t in ("t1", "t2", "t3")] == [False, False, False]
    assert notes_backend["consent"] == [("ref-1", True)], "consent keyed like the status callback"
    taken = ["Prefers afternoon showings", "Would love waterfront or a pond in the backyard"]
    assert notes_backend["saved"] == [("ref-1", n) for n in taken], "each note written when taken"
    assert notes_backend["delivered"] == [("ref-1", taken)]


def test_without_a_yes_save_note_refuses_and_nothing_is_delivered(monkeypatch, notes_backend):
    _, agent, _, _ = _run(monkeypatch, [], [
        _tool(el.TOOL_SAVE_NOTE, "t1", note="Prefers afternoons"),
        _tool(el.TOOL_NOTE_CONSENT, "t2", granted=False),
        _tool(el.TOOL_SAVE_NOTE, "t3", note="Prefers afternoons"),
    ])
    results = _results(agent)
    assert results["t1"]["is_error"] and results["t3"]["is_error"]
    assert "do not say you have noted" in results["t3"]["result"]
    assert notes_backend["delivered"] == [] and notes_backend["saved"] == []


def test_a_yes_with_no_call_session_keeps_nothing(monkeypatch, notes_backend):
    notes_backend["session_exists"] = False
    _, agent, _, bridge = _run(monkeypatch, [], [
        _tool(el.TOOL_NOTE_CONSENT, "t1", granted=True),
        _tool(el.TOOL_SAVE_NOTE, "t2", note="Prefers afternoons"),
    ])
    results = _results(agent)
    assert results["t1"]["is_error"] and results["t2"]["is_error"]
    assert bridge.notes == [] and notes_backend["delivered"] == [] and notes_backend["saved"] == []


def test_inbound_calls_do_not_use_the_note_tools(monkeypatch, notes_backend):
    import inbound_voice

    async def noop(*_a, **_k):
        return None

    monkeypatch.setattr(inbound_voice, "mark_inbound_streaming", noop)
    monkeypatch.setattr(inbound_voice, "finalize_inbound_voice_call", noop)
    _, agent, _, _ = _run(monkeypatch, [], [_tool(el.TOOL_NOTE_CONSENT, "t1", granted=True)],
                          state={"direction": "inbound"})
    assert _results(agent)["t1"]["is_error"] and notes_backend["consent"] == []


def test_the_call_notes_read_as_the_callers_consented_words():
    import commands_api

    body = commands_api.format_call_notes(["Prefers afternoon showings"])
    assert "the caller agreed to notes" in body and "- Prefers afternoon showings" in body
    assert commands_api.AI_CALL_NOTE_AUTHOR == "neoh-ai-call", "never the agent's own id"


def test_a_non_mulaw_stream_is_refused():
    bad = {"start": {"streamId": "s", "mediaFormat": {"encoding": "audio/x-l16", "sampleRate": 16000}}}
    with pytest.raises(el.ElevenLabsRealtimeError):
        el.PlivoElevenLabsBridge(FakePlivo([]), "c", bad, SETTINGS, connect=lambda *a, **k: None)


def test_live_voice_is_enabled_only_when_elevenlabs_is_fully_configured(monkeypatch):
    import plivo_call_handler

    monkeypatch.setenv("ORACLE_PLIVO_REALTIME_PROVIDER", "elevenlabs")
    monkeypatch.setenv("ORACLE_PLIVO_QWEN_REALTIME_ENABLED", "0")
    monkeypatch.delenv("ELEVENLABS_AGENT_ID", raising=False)
    monkeypatch.setenv("ELEVENLABS_API_KEY", "k")
    assert plivo_call_handler.plivo_qwen_enabled() is False, "no agent id: the honest fallback"
    monkeypatch.setenv("ELEVENLABS_AGENT_ID", "agent_1")
    assert plivo_call_handler.plivo_qwen_enabled() is True
    assert plivo_call_handler.plivo_qwen_enabled({"qwen_realtime_enabled": False}) is False
    monkeypatch.setenv("ORACLE_PLIVO_REALTIME_PROVIDER", "qwen")
    assert plivo_call_handler.plivo_qwen_enabled() is False, "qwen stays behind its own flag"


def test_the_provisioned_agent_matches_what_the_bridge_relies_on(monkeypatch):
    spec = importlib.util.spec_from_file_location("el_agent", REPO / "scripts" / "elevenlabs-agent.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    cfg = mod.agent_config("staging")
    conv, plat = cfg["conversation_config"], cfg["platform_settings"]
    assert conv["asr"]["user_input_audio_format"] == el.AUDIO_FORMAT
    assert conv["tts"]["agent_output_audio_format"] == el.AUDIO_FORMAT
    assert plat["auth"]["enable_auth"] is True, "signed URLs only"
    assert plat["privacy"]["record_voice"] is False
    assert plat["overrides"]["conversation_config_override"]["agent"]["prompt"]["prompt"] is True
    assert conv["conversation"]["max_duration_seconds"] <= 600
    tools = {t["name"]: t for t in mod.tool_configs()}
    assert set(tools) == {el.TOOL_NOTE_CONSENT, el.TOOL_SAVE_NOTE}
    assert all(t["type"] == "client" and t["expects_response"] for t in tools.values())
    assert mod.agent_config("staging", ["a", "b"])["conversation_config"]["agent"]["prompt"]["tool_ids"] == ["a", "b"]


def test_the_approved_call_carries_its_approved_fields_as_the_briefing():
    """The approved command's reason, request, property and opening (34.3)."""
    import inspect

    import command_job_executor  # the command executor (35-02 slice 11)

    src = inspect.getsource(command_job_executor)
    at = src.index("await initialize_outbound_plivo_call_state(")
    assert "briefing=briefing_from_draft(draft, on_behalf_of=on_behalf_of)" in src[at:at + 500]


# ── A spoken "stop" on an outbound call (L09-05, AC09.05) ───────────────────

def _said(text):
    return {"type": "user_transcript", "user_transcription_event": {"user_transcript": text}}


@pytest.fixture
def recorded(monkeypatch):
    import voice_opt_out

    calls = []

    async def record(state):
        calls.append(dict(state))

    monkeypatch.setattr(voice_opt_out, "record_outbound_opt_out", record)
    return calls


def test_an_outbound_stop_suppresses_the_number_and_ends_the_call(monkeypatch, recorded):
    state = {"direction": "outbound", "tenant_id": "t-1", "callee": "+13025550101"}
    with pytest.raises(el.ElevenLabsCallOptOut) as ended:
        _run(monkeypatch, [], [_said("Who is this?"), _said("I'm not interested, stop.")], state=state)
    # A limit subclass: the Plivo handler already hangs up on it.
    assert isinstance(ended.value, el.ElevenLabsCallLimitReached)
    assert recorded == [state]


def test_stop_as_an_ordinary_verb_does_not_end_the_call(monkeypatch, recorded):
    state = {"direction": "outbound", "tenant_id": "t-1", "callee": "+13025550101"}
    _, _, _, bridge = _run(monkeypatch, [], [_said("Can you stop by the house on Tuesday?")], state=state)
    assert recorded == [] and bridge._transcript == [], "and still nothing said is kept"


INBOUND = {"direction": "inbound", "tenant_id": "11111111-1111-4111-8111-111111111111",
           "agent_id": "agent@example.test"}


@pytest.fixture
def inbound_recorded(monkeypatch):
    """record_inbound_opt_out replaced; each call is (call_id, state)."""
    import inbound_voice

    calls = []

    async def record(call_sid, state):
        calls.append((call_sid, dict(state)))
        return True

    monkeypatch.setattr(inbound_voice, "record_inbound_opt_out", record)
    return calls


def _finalize_fails(monkeypatch):
    import inbound_voice

    async def broken(*_a, **_k):
        raise RuntimeError("database went away at hang-up")

    async def nothing(*_a, **_k):
        return None

    monkeypatch.setattr(inbound_voice, "finalize_inbound_voice_call", broken)
    monkeypatch.setattr(inbound_voice, "mark_inbound_streaming", nothing)


def test_an_inbound_opt_out_is_recorded_when_said_even_if_finalize_fails(monkeypatch, recorded, inbound_recorded):
    """RUN-02 (P0): the suppression used to be written only by finalize, whose
    failure every bridge swallows; a TCPA opt-out was lost on a DB blip."""
    _finalize_fails(monkeypatch)
    _, _, _, bridge = _run(monkeypatch, [], [_said("Hi, I'm selling a house."),
                                             _said("Actually, please don't call me again.")],
                           state=INBOUND)
    assert [state["direction"] for _, state in inbound_recorded] == ["inbound"]
    assert inbound_recorded[0][0] == bridge.call_uuid
    assert recorded == [], "not the outbound recorder"


def test_an_inbound_opt_out_does_not_end_the_call_and_is_written_once(monkeypatch, inbound_recorded):
    _finalize_fails(monkeypatch)
    _, _, _, bridge = _run(monkeypatch, [], [_said("stop"), _said("I said stop."), _said("And my number is ...")],
                           state=INBOUND)
    assert len(inbound_recorded) == 1
    assert len(bridge._transcript) == 3, "the call went on; the caller may still leave a message"


def test_a_failed_inbound_write_is_tried_again_on_the_next_opt_out(monkeypatch):
    import inbound_voice

    attempts = []

    async def flaky(call_sid, state):
        attempts.append(call_sid)
        if len(attempts) == 1:
            raise inbound_voice.InboundOptOutNotRecorded("database blip")
        return True

    monkeypatch.setattr(inbound_voice, "record_inbound_opt_out", flaky)
    _finalize_fails(monkeypatch)
    _run(monkeypatch, [], [_said("Take me off your list."), _said("Do not call me again."), _said("stop")],
         state=INBOUND)
    assert len(attempts) == 2, "retried after the failure, then stopped once recorded"


def test_ordinary_inbound_conversation_records_nothing(monkeypatch, inbound_recorded):
    _finalize_fails(monkeypatch)
    _run(monkeypatch, [], [_said("Can you stop by the house on Tuesday?")], state=INBOUND)
    assert inbound_recorded == []


def test_a_failed_suppression_still_ends_the_call(monkeypatch):
    import voice_opt_out

    async def broken(state):
        raise voice_opt_out.OptOutNotRecorded("database down")

    monkeypatch.setattr(voice_opt_out, "record_outbound_opt_out", broken)
    with pytest.raises(el.ElevenLabsCallOptOut):
        _run(monkeypatch, [], [_said("Take me off your list.")],
             state={"direction": "outbound", "tenant_id": "t-1", "callee": "+13025550101"})


def test_the_qwen_bridges_honour_an_outbound_stop_too(monkeypatch, recorded):
    """One hook in QwenOmniRealtimeBridge serves the Twilio and Plivo bridges."""
    import types

    import qwen_omni_realtime as q

    bridge = types.SimpleNamespace(_call_state={"direction": "outbound", "tenant_id": "t-1",
                                                "callee": "+13025550101"},
                                   call_connection_id="call-1", _turns=0, _max_turns=20)
    with pytest.raises(q.QwenCallOptOut) as ended:
        asyncio.run(q.QwenOmniRealtimeBridge._on_transcript_completed(bridge, "caller", "Do not call me again."))
    assert isinstance(ended.value, q.QwenCallLimitReached) and len(recorded) == 1
    no_state = types.SimpleNamespace(call_connection_id="acs-1", _turns=0, _max_turns=20)
    asyncio.run(q.QwenOmniRealtimeBridge._on_transcript_completed(no_state, "caller", "stop"))
    assert len(recorded) == 1, "ACS (no call state) is not handled here"


def test_the_qwen_bridges_record_an_inbound_opt_out_when_said(monkeypatch, recorded, inbound_recorded):
    """RUN-02: the same hook serves the Twilio and Plivo inbound bridges, and
    does not end the call."""
    import types

    import qwen_omni_realtime as q

    bridge = types.SimpleNamespace(_call_state=dict(INBOUND), call_connection_id="call-2",
                                   _turns=0, _max_turns=20)
    asyncio.run(q.QwenOmniRealtimeBridge._on_transcript_completed(bridge, "caller", "Do not call me again."))
    asyncio.run(q.QwenOmniRealtimeBridge._on_transcript_completed(bridge, "caller", "stop"))
    assert [sid for sid, _ in inbound_recorded] == ["call-2"]
    assert recorded == []


def test_the_record_stores_no_words():
    import voice_opt_out

    assert voice_opt_out.SOURCE_TEXT == "outbound AI call: callee asked not to be contacted"
    assert voice_opt_out.spoken_opt_out("") is False


def test_a_hang_up_cannot_cancel_an_inbound_opt_out_write(monkeypatch):
    """RUN-06 for inbound (RUN-02's mid-call write): cancelling the bridge's
    task as the caller hangs up does not cancel the suppression write."""
    import inbound_voice
    import voice_opt_out

    written = []

    async def slow_record(call_sid, state):
        await asyncio.sleep(0.05)
        written.append(call_sid)
        return True

    monkeypatch.setattr(inbound_voice, "record_inbound_opt_out", slow_record)

    async def scenario():
        call = asyncio.ensure_future(voice_opt_out.honour_inbound(dict(INBOUND), "call-3"))
        await asyncio.sleep(0.01)
        call.cancel()
        try:
            await call
        except asyncio.CancelledError:
            pass
        await asyncio.sleep(0.1)
        return written

    assert asyncio.run(scenario()) == ["call-3"]


# ── Both media tasks are joined before run() returns (external audit 23.7) ──

class _SilentAgent(FakeAgent):
    """An agent that, after its script, stays connected and says nothing."""

    async def __anext__(self):
        if self.events:
            return await super().__anext__()
        await asyncio.sleep(3600)


def _signed_and_state(monkeypatch, state=None):
    import plivo_call_handler

    async def fake_state(uuid, **_kw):
        return dict(state) if state is not None else {"direction": "outbound", "briefing": "x"}

    async def signed(_settings):
        return "wss://signed.example/conv"

    monkeypatch.setattr(plivo_call_handler, "load_plivo_call_state", fake_state)
    return signed


def _stream_tasks(monkeypatch):
    """The bridge's two media tasks, as asyncio.create_task made them."""
    created = []
    real = asyncio.create_task

    def spy(coro, **kwargs):
        task = real(coro, **kwargs)
        if getattr(coro, "__qualname__", "").startswith("PlivoElevenLabsBridge."):
            created.append(task)
        return task

    monkeypatch.setattr(asyncio, "create_task", spy)
    return created


@pytest.mark.parametrize("winner", ["caller hangs up", "agent fails"])
def test_both_media_tasks_are_done_when_run_returns(monkeypatch, winner):
    signed = _signed_and_state(monkeypatch)
    created = _stream_tasks(monkeypatch)

    async def scenario():
        if winner == "caller hangs up":
            plivo, agent = FakePlivo([{"event": "stop"}]), _SilentAgent([], asyncio.Event())
        else:   # the Plivo side never ends on its own
            plivo = FakePlivo([])
            agent = _SilentAgent([{"type": "client_error", "error_event": {"code": 1011}}], asyncio.Event())
        bridge = el.PlivoElevenLabsBridge(plivo, "c-1", START, SETTINGS, connect=Connect(agent), signed_url=signed)
        error = None
        async with asyncio.timeout(5):   # not wait_for: no extra task, no extra loop turn
            try:
                await bridge.run()
            except el.ElevenLabsRealtimeError as exc:
                error = exc
        # Checked before this coroutine yields once: nothing ran after run().
        return [(t.get_coro().__qualname__, t.done()) for t in created], error

    states, error = asyncio.run(scenario())
    assert len(states) == 2
    assert all(done for _, done in states), f"a media task still running after run() returned: {states}"
    assert (error is not None) == (winner == "agent fails")


@pytest.mark.parametrize("plivo_side", ["stop", "socket closed"])
def test_a_hang_up_at_the_same_moment_as_an_agent_error(monkeypatch, plivo_side):
    """Both media tasks finish in the same loop turn: the agent's error is the
    one raised (never masked by the hang-up), the other side's outcome is
    retrieved, and the consented call's notes are closed out once."""
    from fastapi import WebSocketDisconnect

    seen = install_notes_backend(monkeypatch)
    signed = _signed_and_state(monkeypatch, {"direction": "outbound", "reference": "ref-sim", "briefing": "x"})
    created = _stream_tasks(monkeypatch)

    async def scenario():
        go, script_done = asyncio.Event(), asyncio.Event()

        class SimAgent(FakeAgent):
            async def __anext__(self):
                if self.events:
                    return json.dumps(self.events.pop(0))
                script_done.set()
                await go.wait()   # no await after this: both sides finish in one turn
                return json.dumps({"type": "client_error",
                                   "error_event": {"code": 1011, "error_name": "internal"}})

        async def receive_text():
            await go.wait()
            if plivo_side == "socket closed":
                raise WebSocketDisconnect(1006)
            return json.dumps({"event": "stop"})

        async def both_at_once():
            await script_done.wait()
            go.set()

        plivo = FakePlivo([])
        plivo.receive_text = receive_text
        agent = SimAgent([_tool(el.TOOL_NOTE_CONSENT, "t1", granted=True),
                          _tool(el.TOOL_SAVE_NOTE, "t2", note="Prefers afternoons")], asyncio.Event())
        bridge = el.PlivoElevenLabsBridge(plivo, "c-1", START, SETTINGS, connect=Connect(agent), signed_url=signed)
        trigger = asyncio.ensure_future(both_at_once())
        with pytest.raises(el.ElevenLabsRealtimeError, match="1011"):
            async with asyncio.timeout(5):
                await bridge.run()
        await trigger
        return [t.done() for t in created]

    assert asyncio.run(scenario()) == [True, True]
    assert seen["delivered"] == [("ref-sim", ["Prefers afternoons"])], "closed out once, with the note"

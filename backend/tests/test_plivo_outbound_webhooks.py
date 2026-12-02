"""The outbound Plivo webhooks: reachable, and authenticated.

Two defects, both from commit 899f604, found while building the release smoke
test's callback check:

1. **Unreachable.** The handlers live under /api/telephony, but the URLs Neoh
   handed Plivo when placing a call were built as /api/commands/…, where no
   route exists. Every AI-placed outbound call through the primary voice
   carrier asked Plivo to fetch its instructions from a 404.

2. **Unauthenticated.** Neither handler validated Plivo's V3 signature. The
   answer route returned the media-stream URL AND bridge token for any posted
   CallUUID with live state; the status route ran call cleanup for any posted
   UUID. The four INBOUND Plivo routes always validated.
"""

from __future__ import annotations

import pathlib
import re

import plivo.utils as plivo_utils
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import plivo_call_handler
import telephony_api

BACKEND = pathlib.Path(__file__).resolve().parent.parent
BASE = "https://neoh.example"
PLATFORM_TOKEN = "platform-token-" + "p" * 20
TENANT_TOKEN = "tenant-token-" + "t" * 22
UUID = "11111111-2222-3333-4444-555555555555"
TENANT = "aaaaaaaa-0000-4000-8000-00000000000a"


# ── 1. Every callback URL we hand a provider is a real route ───────────────

def _route_regexes():
    import server

    out = []
    for r in server.app.routes:
        path = getattr(r, "path", None)
        if not path:
            continue
        rx = "^" + re.sub(r"\\{[^}]+\\}", "[^/]+", re.escape(path)) + "$"
        out.append((re.compile(rx), set(getattr(r, "methods", None) or [])))
    return out


def _resolves(path: str, method: str = "POST") -> bool:
    return any(rx.match(path) and method in methods for rx, methods in _route_regexes())


def test_the_outbound_plivo_urls_resolve_to_mounted_routes():
    assert _resolves(telephony_api.PLIVO_OUTBOUND_ANSWER_PATH)
    assert _resolves(telephony_api.PLIVO_OUTBOUND_STATUS_PATH)


def test_commands_api_imports_the_paths_instead_of_retyping_them():
    """The defect was two hand-typed strings that disagreed. The URL now comes
    from the module that owns the route. (The command executor that builds it
    moved from commands_api to command_job_executor in 35-02 slice 11.)"""
    src = (BACKEND / "command_job_executor.py").read_text(encoding="utf-8")
    assert "PLIVO_OUTBOUND_ANSWER_PATH" in src and "PLIVO_OUTBOUND_STATUS_PATH" in src
    code = "\n".join(l for l in src.splitlines() if not l.lstrip().startswith("#"))
    assert '/webhooks/plivo"' not in code and "/webhooks/plivo/status\"" not in code


@pytest.mark.parametrize("module", ["commands_api.py", "command_job_executor.py", "telephony_api.py",
                                    "twilio_voice_routes.py"])
def test_every_literal_callback_url_resolves(module):
    """The general form: any `f"{base}/api/…"` URL a module builds for a
    provider must name a mounted route. Catches the next re-typed path, not
    just this one."""
    src = (BACKEND / module).read_text(encoding="utf-8")
    # Join implicitly concatenated literals ("…/inbound/"\n  f"{key}/transfer")
    # so a URL split across lines is checked whole, not truncated.
    src = re.sub(r'"\s*\n\s*f?"', "", src)
    paths = set(re.findall(r'f"\{base\}(/api/[^"]+)"', src))
    unresolved = []
    for p in paths:
        concrete = re.sub(r"\{[^}]+\}", "x", p)   # an interpolated segment
        concrete = concrete.split("?")[0]
        if not (_resolves(concrete, "POST") or _resolves(concrete, "GET")):
            unresolved.append(p)
    assert not unresolved, f"{module} hands providers URLs with no route: {unresolved}"


# ── 2. Authentication ──────────────────────────────────────────────────────

def _sign(path: str, params: dict[str, str], token: str, nonce: str = "nonce-1") -> dict:
    url = f"{BASE}{path}"
    sig = plivo_utils.signature_v3.get_signature_v3(
        token,
        plivo_utils.signature_v3.construct_post_url(url, dict(params)).decode("utf-8"),
        nonce,
    ).decode("utf-8")
    return {"X-Plivo-Signature-V3": sig, "X-Plivo-Signature-V3-Nonce": nonce}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("ORACLE_PUBLIC_BASE_URL", BASE)
    monkeypatch.setenv("PLIVO_AUTH_TOKEN", PLATFORM_TOKEN)
    monkeypatch.delenv("PLIVO_AUTH_TOKEN_PREVIOUS", raising=False)

    # A placed call's state after the provider ack (record_outbound_plivo_reference).
    state = {"value": {"tenant_id": TENANT, "account_id": "MAPLATFORM",
                       "direction": "outbound", "qwen_realtime_enabled": False,
                       "reference": UUID}}
    cleaned: list[str] = []

    async def fake_load(uuid, wait_for_initialization=False):
        return state["value"]

    async def fake_cleanup(uuid):
        cleaned.append(uuid)

    async def fake_creds(ctx):
        return {"auth_id": "MATENANT", "auth_token": TENANT_TOKEN}

    monkeypatch.setattr(plivo_call_handler, "load_plivo_call_state", fake_load)
    monkeypatch.setattr(plivo_call_handler, "cleanup_plivo_call", fake_cleanup)
    monkeypatch.setattr(plivo_call_handler, "plivo_qwen_enabled", lambda s=None: False)
    monkeypatch.setattr(telephony_api, "_plivo_credentials", fake_creds)

    async def outcome_recorded(provider, ref, status, duration, **_kw):
        return None  # the outcome write succeeds unless a test says otherwise (RUN-05)

    import commands_api

    monkeypatch.setattr(commands_api, "accept_call_outcome", outcome_recorded)

    app = FastAPI()
    app.include_router(telephony_api.router)
    c = TestClient(app)
    c.state_box, c.cleaned = state, cleaned
    return c


ANSWER = telephony_api.PLIVO_OUTBOUND_ANSWER_PATH
STATUS = telephony_api.PLIVO_OUTBOUND_STATUS_PATH


def test_answer_refuses_an_unsigned_request_for_a_live_call(client):
    """It used to hand out the stream URL and bridge token here."""
    r = client.post(ANSWER, data={"CallUUID": UUID})
    assert r.status_code == 400
    assert "stream" not in r.text.lower() and "token" not in r.text.lower()


def test_answer_accepts_a_correctly_signed_request(client):
    params = {"CallUUID": UUID}
    r = client.post(ANSWER, data=params, headers=_sign(ANSWER, params, PLATFORM_TOKEN))
    # Past validation; realtime is off in this fixture, so it declines politely.
    assert r.status_code == 200 and "unavailable" in r.text


def test_answer_for_an_unknown_call_hangs_up_without_detail(client):
    client.state_box["value"] = None
    r = client.post(ANSWER, data={"CallUUID": UUID})
    assert r.status_code == 200 and "cannot be connected safely" in r.text


def test_status_refuses_an_unsigned_request_and_does_not_clean_up(client):
    """It used to tear down any live call whose UUID was posted to it."""
    r = client.post(STATUS, data={"CallUUID": UUID, "CallStatus": "completed"})
    assert r.status_code == 400
    assert client.cleaned == []


def _outcome(monkeypatch, *results):
    """accept_call_outcome (24.4: store, then apply) answers with each result in turn (an exception is
    raised); returns the calls it saw."""
    import commands_api

    calls = []

    async def record(provider, ref, status, duration, **_kw):
        calls.append((ref, status))
        result = results[min(len(calls), len(results)) - 1]
        if isinstance(result, Exception):
            raise result

    monkeypatch.setattr(commands_api, "accept_call_outcome", record)
    return calls


def test_status_cleans_up_when_signed(client, monkeypatch):
    _outcome(monkeypatch, None)
    params = {"CallUUID": UUID, "CallStatus": "completed"}
    r = client.post(STATUS, data=params, headers=_sign(STATUS, params, PLATFORM_TOKEN))
    assert r.status_code == 204 and client.cleaned == [UUID]


def test_an_unrecorded_outcome_keeps_the_call_and_asks_for_a_retry(client, monkeypatch):
    """RUN-05: the outcome write failing used to be logged, the call state
    cleaned up and 204 returned — the outcome (and a speed-to-lead call's only
    lead_engaged meter) was lost, and a retry found nothing to record."""
    calls = _outcome(monkeypatch, OSError("database went away"), None)
    params = {"CallUUID": UUID, "CallStatus": "completed", "Duration": "42"}
    first = client.post(STATUS, data=params, headers=_sign(STATUS, params, PLATFORM_TOKEN))
    assert first.status_code == 503 and client.cleaned == [], "state kept"
    again = client.post(STATUS, data=params, headers=_sign(STATUS, params, PLATFORM_TOKEN, nonce="nonce-2"))
    assert again.status_code == 204 and client.cleaned == [UUID]
    assert len(calls) == 2, "recorded on the retry"


REQUEST = "99999999-8888-7777-6666-555555555555"


def test_an_outbound_call_is_found_by_its_request_id_and_aliased(monkeypatch):
    """Placing a call returns the REQUEST id and the worker stores state under
    it; Plivo's answer callback names the CALL id and sends RequestUUID too.
    The first real staging call was refused as unmanaged because only CallUUID
    was looked up (2026-10-04)."""
    import asyncio

    store = {REQUEST: {"tenant_id": TENANT, "direction": "outbound"}}
    saved = {}

    async def fake_load(uuid, wait_for_initialization=False):
        return store.get(uuid)

    async def fake_save(uuid, state):
        saved[uuid] = state

    monkeypatch.setattr(plivo_call_handler, "load_plivo_call_state", fake_load)
    monkeypatch.setattr(plivo_call_handler, "_save_call_state", fake_save)
    state = asyncio.run(plivo_call_handler.resolve_outbound_plivo_call_state(UUID, REQUEST))
    assert state["tenant_id"] == TENANT and state["request_uuid"] == REQUEST
    # Resolving runs before the signature check, so it never writes.
    assert saved == {}
    asyncio.run(plivo_call_handler.bind_outbound_plivo_call_id(UUID, state))
    assert saved[UUID]["request_uuid"] == REQUEST  # later lookups by CallUUID hit directly
    assert asyncio.run(plivo_call_handler.resolve_outbound_plivo_call_state(UUID, "")) is None


def test_an_unsigned_answer_never_binds_a_call_id(client, monkeypatch):
    """A forged answer naming a real request id must not alias that call's
    state under an attacker-chosen CallUUID."""
    bound = []

    async def by_request(uuid, request_uuid="", correlation="", wait_for_initialization=False):
        return {**client.state_box["value"], "request_uuid": REQUEST}

    async def fake_bind(uuid, state):
        bound.append(uuid)

    monkeypatch.setattr(plivo_call_handler, "resolve_outbound_plivo_call_state", by_request)
    monkeypatch.setattr(plivo_call_handler, "bind_outbound_plivo_call_id", fake_bind)
    r = client.post(ANSWER, data={"CallUUID": UUID, "RequestUUID": REQUEST})
    assert r.status_code == 400
    assert bound == []


def test_answer_accepts_a_call_known_only_by_its_request_id(client, monkeypatch):
    async def by_request(uuid, request_uuid="", correlation="", wait_for_initialization=False):
        return client.state_box["value"] if request_uuid == REQUEST else None

    monkeypatch.setattr(plivo_call_handler, "resolve_outbound_plivo_call_state", by_request)
    params = {"CallUUID": UUID, "RequestUUID": REQUEST}
    r = client.post(ANSWER, data=params, headers=_sign(ANSWER, params, PLATFORM_TOKEN))
    assert r.status_code == 200 and "cannot be connected safely" not in r.text
    # With realtime off, the answered call still opens with the AI disclosure.
    assert "automated AI assistant" in r.text


@pytest.mark.parametrize("response, expected", [
    (type("R", (), {"request_uuid": "req-1"})(), "req-1"),
    ({"request_uuid": "req-2"}, "req-2"),
    ({"request_uuid": ["req-3"]}, "req-3"),
    ({"call_uuid": "call-4"}, "call-4"),
    ({"api_id": "x", "message": "call fired"}, ""),
    (None, ""),
])
def test_the_call_id_is_read_from_every_response_shape(response, expected):
    from voice_provider import plivo_identifier

    assert plivo_identifier(response, "request_uuid", "call_uuid") == expected


class _LiveCalls:
    def __init__(self, answers):
        self.answers, self.calls = list(answers), []

    def list_ids(self, **kwargs):
        self.calls.append(kwargs)
        return self.answers.pop(0) if self.answers else {"calls": []}


def test_a_placed_call_with_no_returned_id_is_found_among_live_calls():
    from types import SimpleNamespace

    from voice_provider import _find_placed_call

    live = _LiveCalls([{"calls": []}, {"calls": ["call-xyz"]}])
    client = SimpleNamespace(live_calls=live)
    assert _find_placed_call(client, "+13025550100", pause_seconds=0) == "call-xyz"
    assert live.calls[0] == {"call_direction": "outbound", "to_number": "13025550100"}


def test_two_live_calls_to_the_number_are_never_guessed_between():
    from types import SimpleNamespace

    from voice_provider import _find_placed_call

    client = SimpleNamespace(live_calls=_LiveCalls([{"calls": ["a", "b"]}]))
    assert _find_placed_call(client, "+13025550100", pause_seconds=0) == ""
    client = SimpleNamespace(live_calls=_LiveCalls([]))
    assert _find_placed_call(client, "+13025550100", attempts=2, pause_seconds=0) == ""


def test_the_tenant_token_counts_only_for_the_account_that_placed_the_call(client):
    """Same rule the inbound routes apply: resolve broadly, confirm with the
    secret of the account that actually owns the call."""
    params = {"CallUUID": UUID, "CallStatus": "completed"}
    # Placed by the PLATFORM account; the tenant's token must not verify it.
    r = client.post(STATUS, data=params, headers=_sign(STATUS, params, TENANT_TOKEN))
    assert r.status_code == 400 and client.cleaned == []
    # Placed by the TENANT's account; now its token does.
    client.state_box["value"] = {**client.state_box["value"], "account_id": "MATENANT"}
    r = client.post(STATUS, data=params, headers=_sign(STATUS, params, TENANT_TOKEN))
    assert r.status_code == 204 and client.cleaned == [UUID]


def test_status_for_an_unknown_call_does_nothing(client):
    client.state_box["value"] = None
    r = client.post(STATUS, data={"CallUUID": UUID, "CallStatus": "completed"})
    assert r.status_code == 204 and client.cleaned == []


CORRELATION = "3f2b1c9e-0d4a-4e8b-9a1f-6c7d8e9f0a1b"


def test_answer_resolves_a_call_by_neohs_own_reference(client, monkeypatch):
    """Plivo's create gave no id, so the state lives only under Neoh's
    correlation reference, carried in the answer URL's query string."""
    bound = []

    async def only_correlation(uuid, wait_for_initialization=False):
        # no id from Plivo yet: the state has no recorded reference
        state = {k: v for k, v in client.state_box["value"].items() if k != "reference"}
        return state if uuid == CORRELATION else None

    async def fake_bind(uuid, state):
        bound.append((uuid, state.get("request_uuid")))

    monkeypatch.setattr(plivo_call_handler, "load_plivo_call_state", only_correlation)
    monkeypatch.setattr(plivo_call_handler, "bind_outbound_plivo_call_id", fake_bind)
    path = f"{ANSWER}?neoh_ref={CORRELATION}"
    params = {"CallUUID": UUID}
    r = client.post(path, data=params, headers=_sign(path, params, PLATFORM_TOKEN))
    assert r.status_code == 200 and "cannot be connected safely" not in r.text
    assert "automated AI assistant" in r.text
    assert bound == [(UUID, CORRELATION)], "the call id is bound only after verification"


def test_the_signature_covers_the_reference_in_the_url(client, monkeypatch):
    """A request signed for the bare path must not validate once a reference
    is in the query: otherwise a captured signature could carry a forged one."""
    async def only_correlation(uuid, wait_for_initialization=False):
        return client.state_box["value"] if uuid == CORRELATION else None

    monkeypatch.setattr(plivo_call_handler, "load_plivo_call_state", only_correlation)
    params = {"CallUUID": UUID}
    r = client.post(f"{ANSWER}?neoh_ref={CORRELATION}", data=params,
                    headers=_sign(ANSWER, params, PLATFORM_TOKEN))
    assert r.status_code == 400


def test_status_reports_the_outcome_under_the_commands_reference(client, monkeypatch):
    recorded = []

    async def only_correlation(uuid, wait_for_initialization=False):
        if uuid == CORRELATION:
            return {**client.state_box["value"], "reference": CORRELATION}
        return None

    async def fake_record(provider, ref, status, duration, **_kw):
        recorded.append((ref, status))

    import commands_api

    monkeypatch.setattr(plivo_call_handler, "load_plivo_call_state", only_correlation)
    monkeypatch.setattr(commands_api, "accept_call_outcome", fake_record)
    path = f"{STATUS}?neoh_ref={CORRELATION}"
    params = {"CallUUID": UUID, "CallStatus": "completed", "Duration": "10"}
    r = client.post(path, data=params, headers=_sign(path, params, PLATFORM_TOKEN))
    assert r.status_code in (200, 204)
    assert recorded == [(CORRELATION, "completed")]
    assert UUID in client.cleaned and CORRELATION in client.cleaned


def test_the_reference_is_recorded_and_aliased(monkeypatch):
    import asyncio

    store = {CORRELATION: {"tenant_id": TENANT, "direction": "outbound"}}

    async def fake_load(uuid, wait_for_initialization=False):
        return store.get(uuid)

    async def fake_save(uuid, state):
        store[uuid] = state

    monkeypatch.setattr(plivo_call_handler, "load_plivo_call_state", fake_load)
    monkeypatch.setattr(plivo_call_handler, "_save_call_state", fake_save)
    asyncio.run(plivo_call_handler.record_outbound_plivo_reference(CORRELATION, REQUEST))
    assert store[CORRELATION]["reference"] == REQUEST
    assert store[REQUEST]["correlation"] == CORRELATION
    # No id from Plivo: the correlation is its own reference, and no alias.
    store2 = {CORRELATION: {"tenant_id": TENANT}}
    store.clear(); store.update(store2)
    asyncio.run(plivo_call_handler.record_outbound_plivo_reference(CORRELATION, CORRELATION))
    assert list(store) == [CORRELATION] and store[CORRELATION]["reference"] == CORRELATION


def test_an_outcome_that_beats_the_provider_ack_is_kept_under_every_id_and_the_state_survives(client, monkeypatch):
    """24.4 review: before the worker records Plivo's reference the state knows
    only Neoh's correlation. The outcome must carry the carrier's RequestUUID
    (the id the session will be written under), and the state must NOT be
    cleaned up — the worker still needs it to record the reference."""
    import commands_api

    seen = {}

    async def accept(provider, ref, status, duration, *, tenant_id, aliases=()):
        seen.update(provider=provider, ref=ref, status=status, aliases=set(aliases), tenant=tenant_id)
        return 0

    async def by_correlation(uuid, request_uuid="", correlation="", wait_for_initialization=False):
        # what resolve_outbound_plivo_call_state returns from the correlation key before the ack
        state = {k: v for k, v in client.state_box["value"].items() if k != "reference"}
        return {**state, "request_uuid": correlation}

    monkeypatch.setattr(commands_api, "accept_call_outcome", accept)
    monkeypatch.setattr(plivo_call_handler, "resolve_outbound_plivo_call_state", by_correlation)
    path = f"{STATUS}?neoh_ref={CORRELATION}"
    params = {"CallUUID": UUID, "RequestUUID": REQUEST, "CallStatus": "busy"}
    r = client.post(path, data=params, headers=_sign(path, params, PLATFORM_TOKEN))
    assert r.status_code == 204
    assert seen["ref"] == CORRELATION and {REQUEST, UUID, CORRELATION} <= seen["aliases"]
    assert seen["tenant"] == TENANT, "the outcome is tied to the brokerage whose state verified it"
    assert client.cleaned == [], "the worker still needs the call state"

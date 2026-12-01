"""The realtime media WebSockets moved to acs_media_routes.py and
carrier_media_routes.py (external audit 35-02, slice 9).

The entry points are re-exported because tests call them through
commands_api, so the re-exports must be the real functions, served from the
commands router at their old paths. The ACS socket reaches
commands_api._run_sync_in_executor through a forwarder, so a patch there still
applies; and nothing the sockets resolve through their own module may linger on
commands_api, or a patch of it there would silently miss them.
"""
from __future__ import annotations

import asyncio

import pytest

import acs_media_routes
import carrier_media_routes
import command_providers
import commands_api

SOCKETS = (
    ("/api/commands/media/acs", acs_media_routes, "acs_qwen_media"),
    ("/api/commands/media/twilio/{media_ref}", carrier_media_routes, "twilio_qwen_media"),
    ("/api/commands/media/plivo", carrier_media_routes, "plivo_qwen_media"),
)


@pytest.mark.parametrize("path,module,name", SOCKETS)
def test_commands_api_re_exports_the_real_socket(path, module, name):
    assert getattr(commands_api, name) is getattr(module, name)


@pytest.mark.parametrize("path,module,name", SOCKETS)
def test_the_socket_is_served_from_the_commands_router(path, module, name):
    served = {(r.path, r.endpoint) for r in commands_api.router.routes}
    assert (path, getattr(module, name)) in served


def test_the_sockets_keep_their_order_around_the_twilio_voice_routes():
    paths = [r.path for r in commands_api.router.routes]
    acs = paths.index("/api/commands/media/acs")
    twilio = paths.index("/api/commands/media/twilio/{media_ref}")
    assert paths.index("/api/commands/webhooks/{provider_name}/refused") == acs - 1
    assert any(p.startswith("/api/commands/webhooks/twilio") for p in paths[acs + 1:twilio])
    assert paths[twilio + 1] == "/api/commands/media/plivo"


def test_the_acs_bridge_lives_only_in_acs_media_routes():
    assert not hasattr(commands_api, "_acs_qwen_media_bridge")
    assert hasattr(acs_media_routes, "_acs_qwen_media_bridge")


def test_the_twilio_socket_hangs_up_with_the_provider_function():
    assert carrier_media_routes.abort_twilio_call is command_providers.abort_twilio_call


def test_the_executor_forwarder_reaches_a_commands_api_patch(monkeypatch):
    seen: list[tuple] = []

    async def stand_in(fn, *args, timeout_seconds=None):
        seen.append((fn, args, timeout_seconds))
        return "patched"

    monkeypatch.setattr(commands_api, "_run_sync_in_executor", stand_in)
    out = asyncio.run(acs_media_routes._run_sync_in_executor(len, "abc", timeout_seconds=5.0))
    assert out == "patched"
    assert seen == [(len, ("abc",), 5.0)]


def test_the_executor_forwarder_runs_the_real_helper():
    assert asyncio.run(acs_media_routes._run_sync_in_executor(len, "abcd", timeout_seconds=5.0)) == 4


@pytest.mark.parametrize("module", (acs_media_routes, carrier_media_routes))
def test_the_sockets_log_to_the_commands_logger(module):
    assert module.logger.name == "oracle.commands"


class _PlivoSocket:
    def __init__(self, frames):
        self.headers = {}
        self.query_params = {"bridge_token": "bound"}
        self.frames = list(frames)
        self.closed_code = None

    async def accept(self):
        return None

    async def close(self, *, code):
        self.closed_code = code

    async def receive_text(self):
        return self.frames.pop(0)


def test_a_plivo_start_frame_the_token_does_not_authorize_is_closed_4403(monkeypatch):
    import json

    import plivo_call_handler

    asked: list[tuple] = []

    async def refuse(call_uuid, token):
        asked.append((call_uuid, token))
        return False

    async def never(*_a, **_k):
        raise AssertionError("an unauthorized call must not reach admission")

    monkeypatch.setattr(plivo_call_handler, "authorize_plivo_media", refuse)
    monkeypatch.setattr(carrier_media_routes, "_state_tenant", never)
    socket = _PlivoSocket([json.dumps({"event": "start", "start": {"callId": "uuid-9"}})])
    asyncio.run(carrier_media_routes.plivo_qwen_media(socket))
    assert asked == [("uuid-9", "bound")]
    assert socket.closed_code == 4403

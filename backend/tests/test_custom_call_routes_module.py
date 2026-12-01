"""The custom telephony provider webhook moved to custom_call_routes.py
(external audit 35-02, slice 7).

The route reaches commands_api._update_call_session through a forwarder, so a
call status still updates the live call session the way the media paths do;
and its brokerage lookup must have exactly one home, or a patch of it on
commands_api would silently miss the route.
"""
from __future__ import annotations

import asyncio

import commands_api
import custom_call_routes


class _Request:
    def __init__(self, payload):
        self._payload = payload

    async def json(self):
        return self._payload


def test_commands_api_re_exports_the_real_route():
    assert commands_api.custom_call_webhook is custom_call_routes.custom_call_webhook


def test_the_route_is_served_from_the_commands_router():
    paths = {(r.path, r.endpoint) for r in commands_api.router.routes}
    assert ("/api/commands/webhooks/custom-call", custom_call_routes.custom_call_webhook) in paths


def test_the_brokerage_lookup_lives_only_in_custom_call_routes():
    assert not hasattr(commands_api, "_call_session_tenant")
    assert hasattr(custom_call_routes, "_call_session_tenant")


def test_a_status_callback_updates_the_call_session_through_commands_api(monkeypatch):
    async def secret(*_a, **_k):
        return "ok"

    seen: list[tuple] = []
    monkeypatch.setattr(custom_call_routes, "_require_webhook_secret", secret)
    monkeypatch.setattr(commands_api, "_update_call_session", lambda *a: seen.append(a))
    for event, status in (("call.connected", "in-progress"), ("hangup", "completed")):
        out = asyncio.run(custom_call_routes.custom_call_webhook(_Request({"event": event, "call_id": "c-9"})))
        assert out == {"accepted": True}
        assert seen[-1] == ("c-9", status)

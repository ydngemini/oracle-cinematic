"""ACS is out of scope (owner decision D-2026-12-01-01): switched off unless
ORACLE_ACS_ENABLED. Off, the EventGrid webhook answers 404 before it reads the
body or checks its secret, and the media socket closes 4404 before it reads a
header or verifies a token. Nothing is deleted: on, both behave as before."""
from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import acs_media_routes
import acs_switch
import commands_api


@pytest.mark.parametrize("value,expected", [(None, False), ("", False), ("0", False), ("no", False),
                                            ("1", True), ("true", True), ("ON", True), (" yes ", True)])
def test_the_switch_is_off_unless_set(monkeypatch, value, expected):
    if value is None:
        monkeypatch.delenv("ORACLE_ACS_ENABLED", raising=False)
    else:
        monkeypatch.setenv("ORACLE_ACS_ENABLED", value)
    assert acs_switch.acs_enabled() is expected


def _client():
    app = FastAPI()
    app.include_router(commands_api.router)
    return TestClient(app)


def test_the_webhook_answers_404_while_off_without_checking_its_secret(monkeypatch):
    monkeypatch.delenv("ORACLE_ACS_ENABLED", raising=False)
    checked = []

    async def secret(*_a, **_k):
        checked.append(True)

    monkeypatch.setattr(commands_api, "_require_webhook_secret", secret)
    response = _client().post("/api/commands/webhooks/acs",
                              json={"eventType": "Microsoft.EventGrid.SubscriptionValidationEvent",
                                    "data": {"validationCode": "abc"}})
    assert response.status_code == 404
    assert response.json()["detail"] == acs_switch.NOT_OFFERED
    assert checked == []


def test_the_webhook_still_works_when_switched_on(monkeypatch):
    monkeypatch.setenv("ORACLE_ACS_ENABLED", "1")

    async def secret(*_a, **_k):
        return None

    monkeypatch.setattr(commands_api, "_require_webhook_secret", secret)
    response = _client().post("/api/commands/webhooks/acs",
                              json={"eventType": "Microsoft.EventGrid.SubscriptionValidationEvent",
                                    "data": {"validationCode": "abc"}})
    assert response.status_code == 200
    assert response.json() == {"validationResponse": "abc"}


class _Socket:
    def __init__(self):
        self.closed_code = None
        self.read = False

    @property
    def headers(self):
        self.read = True
        return {}

    async def close(self, *, code):
        self.closed_code = code


def test_the_media_socket_closes_4404_while_off_before_reading_anything(monkeypatch):
    monkeypatch.delenv("ORACLE_ACS_ENABLED", raising=False)

    async def never(*_a, **_k):
        raise AssertionError("no token may be verified while ACS is off")

    monkeypatch.setattr(acs_media_routes, "_run_sync_in_executor", never)
    socket = _Socket()
    asyncio.run(acs_media_routes.acs_qwen_media(socket))
    assert socket.closed_code == acs_switch.DISABLED_CLOSE_CODE == 4404
    assert socket.read is False


def test_the_media_socket_checks_its_token_when_switched_on(monkeypatch):
    monkeypatch.setenv("ORACLE_ACS_ENABLED", "1")
    asked = []

    async def refuse(fn, authorization, **_k):
        asked.append(authorization)
        return False

    monkeypatch.setattr(acs_media_routes, "_run_sync_in_executor", refuse)
    socket = _Socket()
    asyncio.run(acs_media_routes.acs_qwen_media(socket))
    assert asked == [""] and socket.closed_code == 4403


def _boot_check(**settings) -> subprocess.CompletedProcess:
    environment = {k: v for k, v in os.environ.items()
                   if not k.startswith(("ORACLE_", "ACS_"))}
    environment.update({"PYTHONPATH": str(Path(__file__).resolve().parents[1]), "ORACLE_SKIP_DOTENV": "1",
                        "ORACLE_ENV": "dev"}, **settings)
    return subprocess.run([sys.executable, "-c", "import config; config.validate_or_die()"],
                          cwd=Path(__file__).resolve().parents[1], env=environment,
                          capture_output=True, text=True, check=False)


def test_startup_reports_no_acs_readiness_while_off():
    result = _boot_check()
    assert result.returncode == 0, result.stderr
    assert "ACS phone calls" not in result.stderr


def test_startup_still_reports_missing_acs_config_when_switched_on():
    result = _boot_check(ORACLE_ACS_ENABLED="1")
    assert result.returncode == 0, result.stderr
    assert "ACS phone calls are NOT operational" in result.stderr

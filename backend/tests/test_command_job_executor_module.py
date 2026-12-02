"""The command executor moved to command_job_executor.py, and the send-refusal
errors and strings to command_refusals.py (external audit 35-02, slice 11).

commands_api still registers the executor with the job runner and re-exports
it. Every function the executor calls reaches commands_api through a
call-time forwarder, so a patch of commands_api.<name> still changes what an
approved send does. The refusal classes are one set of objects, so the
executor's `except RequesterMayNotContact` catches what commands_api raises.
"""
from __future__ import annotations

import ast
import asyncio
from pathlib import Path

import pytest

import automation_jobs
import command_job_executor as cje
import command_refusals
import commands_api

BACKEND = Path(__file__).resolve().parents[1]

FORWARDED = (
    "tenant_tx", "guard_outreach", "load_agent_identity", "place_twilio_call",
    "place_custom_http_call", "abort_twilio_call", "_load_provider_credential",
    "_load_google_access_token", "_resolve_email_provider", "_requester_may_contact",
    "_destination_still_on_record", "_provider_submission_is_uncertain",
    "declared_sms_purpose", "create_google_calendar_event", "send_twilio_sms",
    "raise_if_deferred", "is_final_attempt", "apply_pending_call_outcomes",
    "_record_send_bookkeeping",
)

REFUSALS = (
    "DestinationNotOnRecord", "RequesterMayNotContact", "SenderNotAMember",
    "NOT_A_MEMBER", "NO_RECORD_ACCESS", "SENDER_NOT_A_MEMBER",
)


def test_commands_api_re_exports_the_real_executor():
    assert commands_api._execute_command_job is cje._execute_command_job


def test_the_job_runner_runs_the_moved_executor():
    assert automation_jobs._HANDLERS["command:execute"] is cje._execute_command_job


@pytest.mark.parametrize("name", REFUSALS)
def test_the_refusals_are_one_set_of_objects(name):
    assert getattr(commands_api, name) is getattr(command_refusals, name)
    if hasattr(cje, name):
        assert getattr(cje, name) is getattr(command_refusals, name)


def test_the_executor_catches_the_refusals_commands_api_raises():
    for name in ("DestinationNotOnRecord", "RequesterMayNotContact", "SenderNotAMember"):
        assert getattr(cje, name) is getattr(commands_api, name)
    assert issubclass(command_refusals.SenderNotAMember, command_refusals.RequesterMayNotContact)


@pytest.mark.parametrize("name", FORWARDED)
def test_the_forwarder_reaches_a_commands_api_patch(monkeypatch, name):
    seen: list[tuple] = []

    def stand_in(*args, **kwargs):
        seen.append((args, kwargs))
        return "patched"

    monkeypatch.setattr(commands_api, name, stand_in)
    assert getattr(cje, name)("a", k=1) == "patched"
    assert seen == [(("a",), {"k": 1})]


def test_every_module_level_function_the_executor_calls_is_forwarded():
    """A function imported directly here would stop seeing a patch on
    commands_api, silently. Only classes, constants and modules may be."""
    tree = ast.parse((BACKEND / "command_job_executor.py").read_text())
    executor = next(n for n in tree.body
                    if isinstance(n, ast.AsyncFunctionDef) and n.name == "_execute_command_job")
    local = {a.asname or a.name for n in ast.walk(executor)
             if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
    local |= {n.id for n in ast.walk(executor) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
    called = {n.func.id for n in ast.walk(executor)
              if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)} - local
    module_functions = {name for name in called
                        if callable(getattr(cje, name, None)) and not isinstance(getattr(cje, name), type)}
    assert module_functions == set(FORWARDED)


def test_the_executor_does_not_import_commands_api_at_load_time():
    tree = ast.parse((BACKEND / "command_job_executor.py").read_text())
    for node in tree.body:
        if isinstance(node, ast.Import):
            assert all(a.name != "commands_api" for a in node.names)
        if isinstance(node, ast.ImportFrom):
            assert node.module != "commands_api"
    assert not any(isinstance(n, (ast.Import, ast.ImportFrom)) for n in ast.parse(
        (BACKEND / "command_refusals.py").read_text()).body)


def test_the_executor_logs_to_the_commands_logger():
    assert cje.logger.name == "oracle.commands"


def test_a_tenant_tx_patch_reaches_the_executor(monkeypatch):
    """End to end through the moved function: the first thing a job does is
    open a tenant transaction, through commands_api.tenant_tx."""

    class Reached(Exception):
        pass

    def tx(_ctx):
        raise Reached

    monkeypatch.setattr(commands_api, "tenant_tx", tx)

    class Reporter:
        job = {"tenant_id": "00000000-0000-0000-0000-0000000000aa"}

    payload = {"command_type": "EMAIL", "command_id": "00000000-0000-0000-0000-0000000000bb"}
    with pytest.raises(Reached):
        asyncio.run(commands_api._execute_command_job(payload, Reporter()))

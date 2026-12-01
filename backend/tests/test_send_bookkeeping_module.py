"""The send bookkeeping and CommandType moved out of commands_api (external
audit 35-02, slice 8).

_execute_command_job stays in commands_api and calls _record_send_bookkeeping
through it, and dozens of tests replace commands_api.tenant_tx around that
path: the forwarder must keep reaching the replaced function, and the enum
must stay one class, or every `command_type is CommandType.SMS` check in the
moved code would be False for commands built by commands_api.
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

import pytest

import command_types
import commands_api
import send_bookkeeping

RE_EXPORTED = ("_SEND_ACTIVITY_SUMMARY", "_SEND_INTERACTION_TYPE", "_event_start",
               "_record_send_bookkeeping")


@pytest.mark.parametrize("name", RE_EXPORTED)
def test_commands_api_re_exports_the_real_object(name):
    assert getattr(commands_api, name) is getattr(send_bookkeeping, name)


def test_command_type_is_one_enum():
    assert commands_api.CommandType is command_types.CommandType is send_bookkeeping.CommandType


def test_tenant_tx_forwards_to_commands_api_when_called(monkeypatch):
    seen = []

    @asynccontextmanager
    async def fake_tx(ctx):
        seen.append(ctx)
        yield "conn"

    monkeypatch.setattr(commands_api, "tenant_tx", fake_tx)

    async def use():
        async with send_bookkeeping.tenant_tx("ctx-1") as conn:
            return conn

    assert asyncio.run(use()) == "conn"
    assert seen == ["ctx-1"]

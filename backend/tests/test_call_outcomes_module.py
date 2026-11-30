"""The call-outcome service moved to call_outcomes.py (external audit 35-02, slice 5).

Every unit test that touches commands_api.accept_call_outcome replaces it, so
nothing else would notice if the re-export pointed somewhere else; and the
media/ACS paths reach live_call_sessions only through commands_api's
_update_call_session wrapper, which no other test drives.
"""
from __future__ import annotations

import asyncio

import pytest

import call_outcomes
import commands_api

PUBLIC = ("accept_call_outcome", "apply_pending_call_outcomes", "expire_call_outcomes",
          "record_call_outcome")
PRIVATE = ("_record_call_answered", "_update_call_session_async", "_release_call_outcome",
           "_confirm_answer_on_timeline", "_CALL_OUTCOME_SUMMARY", "_CALL_TIMELINE_LOCK",
           "_CALL_ANSWER_NOT_CONFIRMED")


@pytest.mark.parametrize("name", PUBLIC)
def test_commands_api_re_exports_the_real_entry_point(name):
    assert getattr(commands_api, name) is getattr(call_outcomes, name)


@pytest.mark.parametrize("name", PRIVATE)
def test_private_helpers_are_not_on_commands_api(name):
    # A patch of commands_api.<helper> would silently miss the functions that
    # call it; without the attribute, monkeypatch.setattr raises instead.
    assert not hasattr(commands_api, name)
    assert hasattr(call_outcomes, name)


def test_the_media_wrapper_schedules_the_session_update(monkeypatch):
    seen: list[tuple] = []

    async def update(call_id, status, outcome=None):
        seen.append((call_id, status, outcome))

    monkeypatch.setattr(call_outcomes, "_update_call_session_async", update)

    async def drive():
        commands_api._update_call_session("call-7", "completed")
        await asyncio.sleep(0)

    asyncio.run(drive())
    assert seen == [("call-7", "completed", None)]

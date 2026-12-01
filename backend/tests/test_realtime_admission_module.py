"""Realtime call admission moved to realtime_admission.py (external audit 35-02, slice 6).

The media WebSockets moved on to acs_media_routes and carrier_media_routes
(slice 9) and import the admission functions from realtime_admission, so those
names must be the real functions there; commands_api no longer carries them, so
a stale patch on it raises. The cap state must have exactly one home, or a
rebound _REALTIME_ACTIVE elsewhere would count against a dict the slot
functions never read.
"""
from __future__ import annotations

import pytest

import acs_media_routes
import carrier_media_routes
import commands_api
import realtime_admission

CALLED_BY_THE_WEBSOCKETS = ("_realtime_refusal", "_acquire_realtime_slot", "_release_realtime_slot",
                            "_state_tenant", "_log_realtime_refused", "_log_realtime_at_cap",
                            "_say_refused_and_end")
STATE_AND_CONSTANTS = ("_REALTIME_ACTIVE", "_REALTIME_ADMISSION_SECONDS", "_REALTIME_ACTOR",
                       "_REALTIME_CAP_DEFAULT", "_REALTIME_CAP_CEILING", "_REALTIME_CAP_ENV",
                       "_realtime_call_cap", "REALTIME_NOT_ENTITLED_CODE", "REALTIME_NOT_OPEN_CODE",
                       "REALTIME_ENTITLEMENT_UNKNOWN_CODE")


@pytest.mark.parametrize("name", CALLED_BY_THE_WEBSOCKETS)
def test_the_carrier_sockets_import_the_real_function(name):
    assert getattr(carrier_media_routes, name) is getattr(realtime_admission, name)


@pytest.mark.parametrize("name", ("_realtime_refusal", "_acquire_realtime_slot", "_release_realtime_slot",
                                  "_log_realtime_refused", "_log_realtime_at_cap"))
def test_the_acs_socket_imports_the_real_function(name):
    assert getattr(acs_media_routes, name) is getattr(realtime_admission, name)


@pytest.mark.parametrize("name", CALLED_BY_THE_WEBSOCKETS)
def test_commands_api_no_longer_carries_the_admission_functions(name):
    # A patch of commands_api.<name> would silently miss the sockets.
    assert not hasattr(commands_api, name)


@pytest.mark.parametrize("name", STATE_AND_CONSTANTS)
def test_state_and_constants_live_only_in_realtime_admission(name):
    # A patch of commands_api.<name> would silently miss the functions that
    # read it; without the attribute, monkeypatch.setattr raises instead.
    assert not hasattr(commands_api, name)
    assert hasattr(realtime_admission, name)


def test_the_slots_count_in_the_module_state(monkeypatch):
    active: dict[str, int] = {}
    monkeypatch.setattr(realtime_admission, "_REALTIME_ACTIVE", active)
    monkeypatch.setattr(realtime_admission, "_realtime_call_cap", lambda: 1)
    assert realtime_admission._acquire_realtime_slot("t1")
    assert active == {"t1": 1}
    assert not realtime_admission._acquire_realtime_slot("t1")
    realtime_admission._release_realtime_slot("t1")
    assert active == {}

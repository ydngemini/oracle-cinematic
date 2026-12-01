"""The command types an approved outbound command can be (moved out of
commands_api in external audit 35-02, slice 8, verbatim; no behaviour change).

Its own module so that the modules split out of commands_api can import it
without importing commands_api (which imports them). commands_api re-exports
it, so commands_api.CommandType is this class: every `is` comparison, every
pydantic model field and every importer (sales_api, tests) sees the same enum.
"""

from __future__ import annotations

from enum import Enum


class CommandType(str, Enum):
    EMAIL = "EMAIL"
    SMS = "SMS"
    CALL = "CALL"
    CALENDAR = "CALENDAR"

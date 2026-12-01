"""The one switch for Azure Communication Services (owner decision
D-2026-12-01-01: ACS is out of scope).

Off unless ``ORACLE_ACS_ENABLED`` is truthy. While off, the ACS EventGrid
webhook (POST /api/commands/webhooks/acs) answers 404 before it reads the
request or checks its secret, and the ACS media WebSocket (/api/commands/media/acs)
closes 4404 before it reads a header or verifies a token, so no ACS call can be
answered, bridged or updated. Startup no longer logs ACS readiness while it is
off. Nothing is deleted: acs_call_handler, the routes and their tests stay, so
turning ACS back on is the owner's decision and one variable away.
"""

from __future__ import annotations

import os

from fastapi import HTTPException, status

NOT_OFFERED = "ACS is not offered on this deployment (owner decision D-2026-12-01-01)."
DISABLED_CLOSE_CODE = 4404


def acs_enabled() -> bool:
    return (os.getenv("ORACLE_ACS_ENABLED") or "").strip().lower() in {"1", "true", "yes", "on"}


async def require_acs_enabled() -> None:
    if not acs_enabled():
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_OFFERED)

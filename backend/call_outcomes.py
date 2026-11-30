"""Carrier call outcomes: a call's status, stored once and applied to its session and timeline.

Moved verbatim out of commands_api.py (external audit 35-02, slice 5): the
live_call_sessions update (_update_call_session_async), the first-response
answer (_record_call_answered), applying a carrier status to the session and
the client's timeline (record_call_outcome, _confirm_answer_on_timeline), the
durable inbox every provider callback goes through (accept_call_outcome,
apply_pending_call_outcomes, _release_call_outcome), the reconciliation
sweep's expiry (expire_call_outcomes), and their wording, locks and limits.
Every write reads as the platform context.

commands_api re-exports the four public entry points (record_call_outcome,
accept_call_outcome, apply_pending_call_outcomes, expire_call_outcomes).
twilio_voice_routes looks commands_api.accept_call_outcome up when it is
called, and telephony_api and reconciliation import from commands_api when
they run, so `monkeypatch.setattr(commands_api, "accept_call_outcome", ...)`
keeps replacing what every carrier callback calls. Calls between the functions
of this module resolve here, not through commands_api: a test that replaces a
helper (_record_call_answered, _update_call_session_async) or the tenant_tx
these functions read through must patch this module. The private helpers are
not re-exported, so such a patch on commands_api raises AttributeError instead
of silently missing. commands_api's own _update_call_session (the media and
ACS paths) calls call_outcomes._update_call_session_async by module attribute
for the same reason.

Logs go to the "oracle.commands" logger, as they did from commands_api.
"""

from __future__ import annotations

import logging
import os
from typing import Optional, Sequence

from call_platform_ctx import _call_platform_ctx
from db.connection import tenant_tx
from tenancy import Role, TenantContext

logger = logging.getLogger("oracle.commands")


async def _update_call_session_async(call_connection_id: str, status: str,
                                     outcome: Optional[str] = None) -> None:
    platform_ctx = TenantContext(
        agent_id="acs-webhook",
        tenant_id=os.getenv(
            "ORACLE_PLATFORM_TENANT_ID",
            "00000000-0000-0000-0000-000000000000",
        ),
        role=Role.PLATFORM_ADMIN,
    )
    async with tenant_tx(platform_ctx) as conn:
        await conn.execute(
            """
            UPDATE live_call_sessions
               -- An answer retried after the hang-up (Twilio retries a 503,
               -- 24.3) must not start the call after it ended.
               SET started_at=CASE WHEN $2='in-progress'
                                    THEN COALESCE(started_at, LEAST(now(), COALESCE(ended_at, now())))
                                    ELSE started_at END,
                   -- The first final callback wins; duplicates do not move it.
                   ended_at=CASE WHEN $2 IN ('completed','failed')
                                  THEN COALESCE(ended_at, now()) ELSE ended_at END,
                   outcome=COALESCE(outcome, $3)
             WHERE provider_call_id=$1
            """,
            call_connection_id,
            status,
            outcome,
        )


#: Provider call statuses, in the words a client timeline should use. Only a
#: status the carrier itself reported ever reaches the timeline; "answered" is
#: written when the carrier says the call was picked up, never before. A
#: Plivo-style "completed" is the carrier finishing the call, not a pickup: it
#: reads "answered" only with positive billed time or after an explicit answer
#: status (external audit 24.8; see record_call_outcome).
_CALL_ANSWER_NOT_CONFIRMED = "Call completed; answer not confirmed"
_CALL_TIMELINE_LOCK = "SELECT pg_advisory_xact_lock(hashtext('call-timeline:' || $1))"
_CALL_OUTCOME_SUMMARY: dict[str, str] = {
    "completed": "Call answered and ended",
    "busy": "Call not connected — line busy",
    "no-answer": "Call not answered",
    "timeout": "Call not answered",
    "failed": "Call failed at the carrier",
    "canceled": "Call canceled before it connected",
    "cancel": "Call canceled before it connected",
}


async def _record_call_answered(provider_call_id: str) -> None:
    import outreach_lifecycle

    platform_ctx = TenantContext(
        agent_id="call-status-webhook",
        tenant_id=os.getenv("ORACLE_PLATFORM_TENANT_ID", "00000000-0000-0000-0000-000000000000"),
        role=Role.PLATFORM_ADMIN,
    )
    try:
        async with tenant_tx(platform_ctx) as conn:
            await outreach_lifecycle.record_call_answered(conn, provider_call_id=provider_call_id)
    except Exception:  # noqa: BLE001 — the carrier status is recorded regardless
        logger.warning("call answer not applied to its first response: %s", provider_call_id,
                       exc_info=True)


async def record_call_outcome(provider_call_id: str, call_status: str,
                              duration_seconds: Optional[int] = None, *,
                              provider: str = "plivo") -> None:
    """Carrier-confirmed call status → live_call_sessions + the client's timeline.

    Plivo's outbound status callback only logged and cleaned up, so an approved
    Neoh call left "Call placed" as the last thing anyone could see — whether
    it was answered was known to the carrier and to nobody here.
    """
    status_value = (call_status or "").strip().lower()
    if not provider_call_id or not status_value:
        return
    import outreach_lifecycle

    if (
        outreach_lifecycle.call_status_stage(status_value, duration_seconds)
        is outreach_lifecycle.Stage.DELIVERED
    ):
        # An answer is the call's delivery (outreach_lifecycle). It is the
        # only point a speed-to-lead call meters lead_engaged; idempotent, so
        # 'answered' followed by 'completed' still counts once.
        await _record_call_answered(provider_call_id)
    if status_value in {"in-progress", "answered"}:
        await _update_call_session_async(provider_call_id, "in-progress")
        await _confirm_answer_on_timeline(provider_call_id)
        return
    summary = _CALL_OUTCOME_SUMMARY.get(status_value)
    if summary is None:
        return
    await _update_call_session_async(provider_call_id, "completed", outcome=status_value)
    # 24.8: with no duration at all, a non-Twilio "completed" says only that
    # the carrier finished the call. It reads "answered" only when the carrier
    # itself reported an answer for this call (a stored in-progress/answered
    # outcome) — the same caution call_status_stage applies to
    # delivery, so the timeline never says "answered" where the lifecycle says
    # it cannot tell. An answer stored after this row is written upgrades it
    # (_confirm_answer_on_timeline).
    answer_unconfirmed_unless_reported = False
    if (status_value == "completed" and duration_seconds is not None and duration_seconds <= 0
            and provider != "twilio"):
        # Plivo reports a never-answered call as completed with zero billed time.
        # Twilio does not: an unanswered Twilio call is no-answer/busy, and its
        # 'completed' at 0 s is an answer hung up at once (already delivered).
        summary = "Call not answered"
    elif status_value == "completed" and duration_seconds:
        minutes, seconds = divmod(int(duration_seconds), 60)
        summary = f"{summary} ({minutes}:{seconds:02d})"
    elif status_value == "completed" and duration_seconds is None and provider != "twilio":
        answer_unconfirmed_unless_reported = True
    platform_ctx = TenantContext(
        agent_id="call-status-webhook",
        tenant_id=os.getenv("ORACLE_PLATFORM_TENANT_ID", "00000000-0000-0000-0000-000000000000"),
        role=Role.PLATFORM_ADMIN,
    )
    try:
        async with tenant_tx(platform_ctx) as conn:
            # One timeline writer per call at a time: this INSERT and a late
            # answer's correction (_confirm_answer_on_timeline) must not miss
            # each other's uncommitted row.
            await conn.execute(_CALL_TIMELINE_LOCK, provider_call_id)
            await conn.execute(
                """
                INSERT INTO client_activities (tenant_id, client_id, kind, summary, meta, actor)
                SELECT s.tenant_id, s.client_id, 'message',
                       CASE WHEN $5::boolean AND NOT ans.answered THEN $6 ELSE $2 END,
                       jsonb_build_object('direction', 'outbound', 'channel', 'call',
                                          'command_id', s.command_id::text,
                                          'provider_call_id', $1::text,
                                          'carrier_status', $3::text,
                                          'duration_seconds', $4::int,
                                          'answer_confirmed',
                                          $7::boolean OR (ans.answered AND $2 <> 'Call not answered')),
                       'carrier'
                  FROM live_call_sessions s
                 -- the carrier itself reported an answer for this call (a
                 -- stored in-progress/answered outcome under its id or an
                 -- alias), never the session start time (transcripts set it)
                 CROSS JOIN LATERAL (SELECT EXISTS (
                       SELECT 1 FROM provider_call_outcomes o
                        WHERE o.tenant_id = s.tenant_id
                          AND o.call_status IN ('in-progress', 'answered')
                          AND (o.provider_call_id = s.provider_call_id
                               OR s.provider_call_id = ANY(o.call_aliases))) AS answered) ans
                 WHERE s.provider_call_id = $1 AND s.client_id IS NOT NULL
                   AND NOT EXISTS (
                       SELECT 1 FROM client_activities a
                        WHERE a.client_id = s.client_id
                          AND a.meta->>'provider_call_id' = $1
                          AND a.meta ? 'carrier_status')
                """,
                provider_call_id, summary, status_value, duration_seconds,
                answer_unconfirmed_unless_reported, _CALL_ANSWER_NOT_CONFIRMED,
                summary.startswith("Call answered") and not answer_unconfirmed_unless_reported,
            )
    except Exception:  # noqa: BLE001 — the status is recorded above; the timeline row is extra
        logger.warning("call outcome not added to the timeline: %s", provider_call_id, exc_info=True)


async def _confirm_answer_on_timeline(provider_call_id: str) -> None:
    """The carrier reported an answer after the call's final status was
    written as "answer not confirmed" (outcomes can apply in either order,
    24.8): the timeline row is corrected, once, to the answer."""
    try:
        async with tenant_tx(_call_platform_ctx("call-status-webhook")) as conn:
            await conn.execute(_CALL_TIMELINE_LOCK, provider_call_id)
            await conn.execute(
                """
                UPDATE client_activities a
                   SET summary = $3,
                       meta = a.meta || jsonb_build_object('answer_confirmed', true)
                  FROM live_call_sessions s
                 WHERE s.provider_call_id = $1 AND a.tenant_id = s.tenant_id
                   AND a.client_id = s.client_id
                   AND a.meta->>'provider_call_id' = $1 AND a.summary = $2
                """,
                provider_call_id, _CALL_ANSWER_NOT_CONFIRMED, _CALL_OUTCOME_SUMMARY["completed"],
            )
    except Exception:  # noqa: BLE001 — the answer is recorded on the session; the wording is extra
        logger.warning("answer not reflected on the timeline: %s", provider_call_id, exc_info=True)


CALL_OUTCOME_KEEP_DAYS = 30
#: An outcome still unmatched after this long is reported by the sweep (A02:
#: a failure is reported as one, not left to expire silently).
CALL_OUTCOME_UNMATCHED_MINUTES = 60


async def accept_call_outcome(provider: str, provider_call_id: str, call_status: str,
                              duration_seconds: Optional[int] = None, *, tenant_id: str,
                              aliases: Sequence[str] = ()) -> int:
    """A verified carrier call outcome, made durable BEFORE the carrier is
    acknowledged, then applied if its call session exists (external audit 24.4).

    The worker writes live_call_sessions only after the provider acknowledges
    the call, so a status callback can arrive first — even before the
    worker has recorded the provider's reference, when the callback knows
    the call only by the pre-submission correlation and the carrier's own ids.
    Every id it knows is kept (`aliases`), and the outcome applies to the
    session written under any of them, when the worker writes it
    (apply_pending_call_outcomes) or by the reconciliation sweep.

    `tenant_id` is the brokerage whose call state verified the callback's
    signature: the outcome applies only to that brokerage's session, so ids a
    brokerage signs for its own Plivo account cannot reach another's.

    Raises if the outcome cannot be stored, or if a matched outcome's session
    update fails, so the route answers 503 and the carrier retries. Returns
    how many outcomes were applied now (0: waiting for the session).
    """
    status_value = (call_status or "").strip().lower()
    if not provider_call_id or not status_value:
        return 0
    if not tenant_id:
        # A verified callback always has its brokerage; without one the outcome
        # cannot be attributed — answered 503, never acknowledged into oblivion.
        raise ValueError("call outcome has no brokerage to belong to")
    known = sorted({str(a)[:128] for a in (provider_call_id, *aliases) if a})[:8]
    async with tenant_tx(_call_platform_ctx("call-status-webhook")) as conn:
        await conn.execute(
            """
            INSERT INTO provider_call_outcomes (provider, provider_call_id, call_status, duration_seconds,
                                                call_aliases, tenant_id)
            VALUES ($1, $2, $3, $4, $5::text[], $6::uuid)
            ON CONFLICT (tenant_id, provider, provider_call_id, call_status) DO UPDATE
               SET duration_seconds = COALESCE(EXCLUDED.duration_seconds, provider_call_outcomes.duration_seconds),
                   call_aliases = (SELECT array_agg(DISTINCT a) FROM unnest(
                       provider_call_outcomes.call_aliases || EXCLUDED.call_aliases) a)
            """,
            provider, provider_call_id[:128], status_value[:40], duration_seconds, known, str(tenant_id))
    return await apply_pending_call_outcomes(known, raise_errors=True)


async def apply_pending_call_outcomes(call_ids: Optional[Sequence[str]] = None, *, limit: int = 200,
                                      raise_errors: bool = False,
                                      only_tenant: Optional[str] = None) -> int:
    """Apply stored outcomes whose call session now exists, oldest first.

    For one call (`call_ids`: the webhook, the worker) or, with none, every
    pending outcome (the reconciliation sweep; `only_tenant` confines it to
    one brokerage). A row matches only a session of its own brokerage.

    Each row is taken under a short lease (claimed_until) in its own brief
    transaction, applied with no connection held, then marked applied: a
    webhook, the worker and the sweep racing apply it once, and a burst of
    callbacks cannot pin two pool connections each. A failure releases the
    lease; a crashed applier's lease lapses and the row is applied again
    (record_call_outcome is idempotent bar a possible repeated timeline entry).
    """
    ids = [str(c) for c in (call_ids or []) if c] or None
    async with tenant_tx(_call_platform_ctx("call-outcome-inbox")) as conn:
        rows = await conn.fetch(
            """
            SELECT o.id
              FROM provider_call_outcomes o
             WHERE o.applied_at IS NULL
               AND ($1::text[] IS NULL OR o.provider_call_id = ANY($1) OR o.call_aliases && $1)
               AND (o.claimed_until IS NULL OR o.claimed_until < now())
               AND ($3::uuid IS NULL OR o.tenant_id = $3)
               AND EXISTS (SELECT 1 FROM live_call_sessions s
                            WHERE s.tenant_id = o.tenant_id
                              AND (s.provider_call_id = o.provider_call_id
                                   OR s.provider_call_id = ANY(o.call_aliases)))
             ORDER BY o.id
             LIMIT $2
            """, ids, limit, only_tenant)
    applied = 0
    for row in rows:
        try:
            async with tenant_tx(_call_platform_ctx("call-outcome-inbox")) as conn:
                claimed = await conn.fetchrow(
                    """
                    UPDATE provider_call_outcomes o SET claimed_until = now() + interval '2 minutes'
                     WHERE o.id = $1 AND o.applied_at IS NULL
                       AND (o.claimed_until IS NULL OR o.claimed_until < now())
                    RETURNING o.id, o.tenant_id, o.provider, o.call_status, o.duration_seconds,
                              (SELECT s.provider_call_id FROM live_call_sessions s
                                WHERE s.tenant_id = o.tenant_id
                                  AND (s.provider_call_id = o.provider_call_id
                                       OR s.provider_call_id = ANY(o.call_aliases))
                                LIMIT 1) AS session_call_id
                    """, row["id"])
            if claimed is None:
                continue          # applied, or being applied, by someone else
            if claimed["session_call_id"] is None:
                await _release_call_outcome(claimed["id"])
                continue
            try:
                await record_call_outcome(claimed["session_call_id"], claimed["call_status"],
                                          claimed["duration_seconds"], provider=claimed["provider"])
            except Exception:
                await _release_call_outcome(claimed["id"])
                raise
            async with tenant_tx(_call_platform_ctx("call-outcome-inbox")) as conn:
                await conn.execute("UPDATE provider_call_outcomes SET applied_at=now(), claimed_until=NULL "
                                   "WHERE id=$1", claimed["id"])
            applied += 1
        except Exception:  # noqa: BLE001 - kept pending; the next applier tries again
            if raise_errors:
                raise
            logger.warning("call outcome %s not applied; kept", row["id"], exc_info=True)
    return applied


async def _release_call_outcome(outcome_id: int) -> None:
    try:
        async with tenant_tx(_call_platform_ctx("call-outcome-inbox")) as conn:
            await conn.execute("UPDATE provider_call_outcomes SET claimed_until=NULL WHERE id=$1", outcome_id)
    except Exception:  # noqa: BLE001 - the lease lapses on its own
        logger.warning("call outcome %s lease not released", outcome_id, exc_info=True)


async def expire_call_outcomes() -> dict[str, int]:
    """Outcomes are deleted after CALL_OUTCOME_KEEP_DAYS (a call id, aliases
    and a status, nothing else). Ones no session ever claimed are counted and
    logged as such; `unmatched` counts those pending past
    CALL_OUTCOME_UNMATCHED_MINUTES now, so the sweep reports them."""
    async with tenant_tx(_call_platform_ctx("call-outcome-inbox")) as conn:
        gone = await conn.fetch(
            "DELETE FROM provider_call_outcomes WHERE received_at < now() - make_interval(days => $1) "
            "RETURNING applied_at IS NOT NULL AS applied", CALL_OUTCOME_KEEP_DAYS)
        unmatched = await conn.fetchval(
            "SELECT count(*) FROM provider_call_outcomes WHERE applied_at IS NULL "
            "AND received_at < now() - make_interval(mins => $1)", CALL_OUTCOME_UNMATCHED_MINUTES)
    never = sum(1 for g in gone if not g["applied"])
    if never:
        logger.warning("%d carrier call outcome(s) expired without ever matching a call session", never)
    if unmatched:
        logger.warning("%d carrier call outcome(s) unmatched for over %d minutes",
                       unmatched, CALL_OUTCOME_UNMATCHED_MINUTES)
    return {"expired_applied": len(gone) - never, "expired_unmatched": never, "unmatched": int(unmatched)}

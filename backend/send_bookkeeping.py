"""What an approved send leaves behind (moved out of commands_api in external
audit 35-02, slice 8, verbatim; no behaviour change): the interaction log,
the activity line and the outcome a delivered email, text, call or calendar
event records on the client's timeline (_record_send_bookkeeping), with the
maps and the calendar start parser it uses (_SEND_INTERACTION_TYPE,
_SEND_ACTIVITY_SUMMARY, _event_start).

commands_api re-exports all four names, so commands_api.X is send_bookkeeping.X
and _execute_command_job (command_job_executor since slice 11) calls the same
function, through a forwarder to commands_api._record_send_bookkeeping.

Monkeypatching: tenant_tx below is a forwarder that looks commands_api.tenant_tx
up when called, so the many tests that replace commands_api.tenant_tx around
_execute_command_job or _record_send_bookkeeping keep reaching this code with
their fake connection, exactly as before the move. A test may also replace
send_bookkeeping.tenant_tx directly. Only tenant_tx is forwarded: every other
name _record_send_bookkeeping reads (sealed_text, _event_start, the _SEND_*
maps, the logger) resolves in this module, so a test that replaces one of
them must patch send_bookkeeping; a patch of it on commands_api would not
reach this code. Logs go to the "oracle.commands" logger,
as they did from commands_api.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any, Optional

import sealed_text
from command_types import CommandType
from tenancy import TenantContext

logger = logging.getLogger("oracle.commands")


def tenant_tx(*args: Any, **kwargs: Any) -> Any:
    """commands_api.tenant_tx, looked up when called (see the module
    docstring). Imported at call time: commands_api imports this module."""
    import commands_api

    return commands_api.tenant_tx(*args, **kwargs)


#: What an approved send looks like in interaction_logs. CALENDAR is absent on
#: purpose: a calendar event is not a touch on a thread, it is an appointment,
#: and it is recorded as an outcome below rather than as an interaction.
_SEND_INTERACTION_TYPE: dict[str, str] = {
    "EMAIL": "email",
    "SMS": "sms",
    "CALL": "call_transcript",
}

#: Timeline wording per approved send — what the provider acknowledged, only.
_SEND_ACTIVITY_SUMMARY: dict[str, str] = {
    "EMAIL": "Email sent (approved in Neoh)",
    "SMS": "Text accepted by the carrier (approved in Neoh)",
    "CALL": "Call placed (approved in Neoh)",
}


def _event_start(draft: dict[str, Any]) -> Optional[datetime]:
    """The scheduled start of a calendar draft, or None if it cannot be read."""
    event = draft.get("event") if isinstance(draft, dict) else None
    start = event.get("start") if isinstance(event, dict) else None
    raw = start.get("dateTime") if isinstance(start, dict) else start
    if not isinstance(raw, str):
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


async def _record_send_bookkeeping(
    ctx: TenantContext,
    *,
    command_id: str,
    command_type: CommandType,
    target: dict[str, Any],
    draft: dict[str, Any],
    provider_result: Any,
    actor: Optional[str] = None,
) -> None:
    """Make an approved send visible to the layers that reason about it.

    Three writes, each in its own SAVEPOINT, none able to fail the caller:

    1. An interaction_logs row. Until now an approved message that a provider
       accepted left NO row here — crm.send_message writes one for manual
       sends, but this worker never did. So a thread could hold a client's
       reply and no send for it to be a reply TO, and intent_states saw the
       brokerage's outreach as silence. chk_interaction_anchor needs a client
       or lead; a command that targets only a contact_id writes nothing and
       says so, because inventing an anchor would be worse than the gap.
    2. lead_response_events.disposition → 'accepted' (0133; 'sent' before),
       via outreach_lifecycle — and 'delivered' if a receipt already arrived.
    3. For a calendar command, an appointment_booked outcome — an actual
       future appointment with a provider reference behind it, which is what
       the vision means by "booked" and what `showings` (a past-tense record)
       cannot represent.
    """
    import outcome_memory
    import outreach_lifecycle

    client_id = target.get("client_id") or None
    lead_id = target.get("lead_id") or None
    reference = getattr(provider_result, "reference", None)
    interaction_type = _SEND_INTERACTION_TYPE.get(command_type.value)

    try:
        async with tenant_tx(ctx) as conn:
            if interaction_type and (client_id or lead_id):
                try:
                    async with conn.transaction():
                        # 0154 (A01): the draft subject is stored only sealed; the
                        # payload is metadata, split the same way as every writer's.
                        subject = draft.get("subject") if isinstance(draft, dict) else None
                        stored, sealed_content = sealed_text.split_json({
                            "command_id": command_id,
                            "provider": getattr(provider_result, "provider", None),
                        }, sealed_text.LOG_CONTENT)
                        await conn.execute(
                            """
                            INSERT INTO interaction_logs
                                (tenant_id, client_id, lead_id, actor_role, interaction_type,
                                 direction, subject, external_message_id, payload, thread_id,
                                 subject_ciphertext, content_ciphertext)
                            SELECT $1::uuid, $2::uuid, $3::uuid, 'agent', $4,
                                   'outbound', NULL, $6, $7::jsonb,
                                   COALESCE(
                                       (SELECT thread_id FROM interaction_logs
                                         WHERE ($2::uuid IS NOT NULL AND client_id = $2::uuid
                                                OR $2::uuid IS NULL AND lead_id = $3::uuid)
                                           AND interaction_type = $4
                                           AND thread_id IS NOT NULL
                                         ORDER BY created_at DESC LIMIT 1),
                                       gen_random_uuid()),
                                   pgp_sym_encrypt(NULLIF($5::text, ''), $8::text, 's2k-mode=1'),
                                   pgp_sym_encrypt($9::text, $8::text, 's2k-mode=1')
                            -- interaction_logs has no dedupe key. A retried
                            -- worker that reaches this block twice must not
                            -- write two sends for one provider reference.
                            WHERE $6::text IS NULL OR NOT EXISTS (
                                SELECT 1 FROM interaction_logs
                                 WHERE external_message_id = $6 AND direction = 'outbound')
                            """,
                            ctx.tenant_id, client_id, lead_id, interaction_type,
                            subject,
                            reference,
                            json.dumps(stored),
                            sealed_text.key_if_needed(ctx.tenant_id, subject, sealed_content),
                            sealed_content,
                        )
                except Exception:  # noqa: BLE001 — best-effort by contract
                    logger.warning("send interaction not recorded for %s", command_id, exc_info=True)
            elif interaction_type:
                logger.warning(
                    "command %s reached a contact with no client or lead anchor; "
                    "no interaction row written (chk_interaction_anchor)", command_id,
                )

            # Accepted, in outreach_lifecycle's words: the provider took it.
            # Not delivered — that needs a carrier receipt or an answer, and is
            # the only stage that meters lead_engaged. A receipt that beat
            # this write is picked up by reconcile_command_delivery. Both run
            # in their own SAVEPOINT; neither can fail the worker.
            await outreach_lifecycle.advance_first_response(
                conn, tenant_id=ctx.tenant_id, command_id=command_id,
                stage=outreach_lifecycle.Stage.ACCEPTED,
            )
            await outreach_lifecycle.reconcile_command_delivery(
                conn, tenant_id=ctx.tenant_id, command_id=command_id,
            )

            # 4. The client's timeline. ClientTimeline reads client_activities
            #    only; until now an approved call, an approved email and a
            #    Twilio text reached the provider and left the relationship
            #    timeline silent (only the Telnyx path wrote a row, inside
            #    record_outbound_message — skipped here so it is not doubled).
            #    The wording states what the provider acknowledged, nothing
            #    more: "accepted" is not "delivered", "placed" is not "answered".
            activity = _SEND_ACTIVITY_SUMMARY.get(command_type.value)
            provider_name = str(getattr(provider_result, "provider", "") or "")
            if (
                client_id and activity
                and not (command_type is CommandType.SMS and provider_name == "telnyx")
            ):
                try:
                    async with conn.transaction():
                        await conn.execute(
                            """
                            INSERT INTO client_activities
                                (tenant_id, client_id, kind, summary, meta, actor)
                            SELECT $1::uuid, $2::uuid, 'message', $3, $4::jsonb, $5
                             WHERE NOT EXISTS (
                                 SELECT 1 FROM client_activities
                                  WHERE client_id = $2::uuid AND meta->>'command_id' = $6)
                            """,
                            ctx.tenant_id, client_id, activity,
                            json.dumps({
                                "direction": "outbound",
                                "channel": command_type.value.lower(),
                                "command_id": command_id,
                                "provider_reference": reference,
                                "approved": True,
                            }),
                            actor or ctx.agent_id,
                            command_id,
                        )
                except Exception:  # noqa: BLE001 — best-effort by contract
                    logger.warning("timeline activity not recorded for %s", command_id, exc_info=True)

            if command_type is CommandType.CALENDAR and (client_id or lead_id):
                await outcome_memory.record_outcome(
                    ctx,
                    outcome_kind="appointment_booked",
                    subject_type="client" if client_id else "lead",
                    subject_id=str(client_id or lead_id),
                    client_id=str(client_id) if client_id else None,
                    source_table="command_executions",
                    source_id=command_id,
                    occurred_at=_event_start(draft) or datetime.now(timezone.utc),
                    detail={"provider_reference": reference},
                    conn=conn,
                )
    except Exception:  # noqa: BLE001 — the send already happened; log and move on
        logger.warning("send bookkeeping skipped for %s", command_id, exc_info=True)

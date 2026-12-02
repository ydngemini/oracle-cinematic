"""The command executor: the automation job ("command:execute") that sends an
approved command (email, text, AI call, calendar event) through its provider,
after the last-moment checks (requester, sender, destination, outreach law),
and records what it left behind (moved out of commands_api in external audit
35-02, slice 11, verbatim; no behaviour change).

commands_api still registers it with the job runner (register_handler at the
same place as before) and re-exports it, so commands_api._execute_command_job
is command_job_executor._execute_command_job and inspect.getsource through
commands_api reads this function.

Name resolution. Before the move every name below was looked up in
commands_api's globals when the job ran, so a test that replaced
commands_api.<name> changed what the executor called. That is kept for every
function the executor calls at module level: each is reached through a
forwarder that looks the commands_api name up when called (the
send_bookkeeping.tenant_tx pattern), which also keeps this module free of a
load-time import of commands_api. The 19 forwarded names are: tenant_tx,
guard_outreach, load_agent_identity, place_twilio_call,
place_custom_http_call, abort_twilio_call, _load_provider_credential,
_load_google_access_token, _resolve_email_provider, _requester_may_contact,
_destination_still_on_record, _provider_submission_is_uncertain,
declared_sms_purpose, create_google_calendar_event, send_twilio_sms,
raise_if_deferred, is_final_attempt, apply_pending_call_outcomes and
_record_send_bookkeeping.

What is not forwarded are the classes, constants, modules and the logger
(billing, ledger, AuditCategory, CommandType, Channel, Purpose, Role,
TenantContext, ProviderConfigurationError, the refusal names, stdlib
modules). They are imported here from the module commands_api imports them
from, so the objects are the same; no test replaces any of them on
commands_api. The refusal classes and strings come from command_refusals, which
commands_api re-exports, so `except RequesterMayNotContact` here catches what
commands_api raises. The function-local imports inside the executor are
unchanged, so patches on those modules (messaging_provider, voice_provider,
twilio_call_handler, plivo_call_handler, telephony_api, ...) still apply.
logger is still 'oracle.commands'.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import uuid
from typing import Any

import billing
from audit_ledger import AuditCategory, ledger
from command_providers import ProviderConfigurationError
from command_refusals import (
    CALENDAR_SENDER_NOT_A_MEMBER_MESSAGE,
    NOT_A_MEMBER,
    SENDER_NOT_A_MEMBER,
    SENDER_NOT_A_MEMBER_MESSAGE,
    DestinationNotOnRecord,
    RequesterMayNotContact,
    SenderNotAMember,
)
from command_types import CommandType
from outreach_compliance import Channel, Purpose
from tenancy import Role, TenantContext

logger = logging.getLogger("oracle.commands")


# Call-time forwarders to commands_api (see the module docstring). Each imports
# commands_api when called: commands_api imports this module.
def tenant_tx(*args: Any, **kwargs: Any) -> Any:
    import commands_api

    return commands_api.tenant_tx(*args, **kwargs)


def guard_outreach(*args: Any, **kwargs: Any) -> Any:
    import commands_api

    return commands_api.guard_outreach(*args, **kwargs)


def load_agent_identity(*args: Any, **kwargs: Any) -> Any:
    import commands_api

    return commands_api.load_agent_identity(*args, **kwargs)


def place_twilio_call(*args: Any, **kwargs: Any) -> Any:
    import commands_api

    return commands_api.place_twilio_call(*args, **kwargs)


def place_custom_http_call(*args: Any, **kwargs: Any) -> Any:
    import commands_api

    return commands_api.place_custom_http_call(*args, **kwargs)


def abort_twilio_call(*args: Any, **kwargs: Any) -> Any:
    import commands_api

    return commands_api.abort_twilio_call(*args, **kwargs)


def _load_provider_credential(*args: Any, **kwargs: Any) -> Any:
    import commands_api

    return commands_api._load_provider_credential(*args, **kwargs)


def _load_google_access_token(*args: Any, **kwargs: Any) -> Any:
    import commands_api

    return commands_api._load_google_access_token(*args, **kwargs)


def _resolve_email_provider(*args: Any, **kwargs: Any) -> Any:
    import commands_api

    return commands_api._resolve_email_provider(*args, **kwargs)


def _requester_may_contact(*args: Any, **kwargs: Any) -> Any:
    import commands_api

    return commands_api._requester_may_contact(*args, **kwargs)


def _destination_still_on_record(*args: Any, **kwargs: Any) -> Any:
    import commands_api

    return commands_api._destination_still_on_record(*args, **kwargs)


def _provider_submission_is_uncertain(*args: Any, **kwargs: Any) -> Any:
    import commands_api

    return commands_api._provider_submission_is_uncertain(*args, **kwargs)


def declared_sms_purpose(*args: Any, **kwargs: Any) -> Any:
    import commands_api

    return commands_api.declared_sms_purpose(*args, **kwargs)


def create_google_calendar_event(*args: Any, **kwargs: Any) -> Any:
    import commands_api

    return commands_api.create_google_calendar_event(*args, **kwargs)


def send_twilio_sms(*args: Any, **kwargs: Any) -> Any:
    import commands_api

    return commands_api.send_twilio_sms(*args, **kwargs)


def raise_if_deferred(*args: Any, **kwargs: Any) -> Any:
    import commands_api

    return commands_api.raise_if_deferred(*args, **kwargs)


def is_final_attempt(*args: Any, **kwargs: Any) -> Any:
    import commands_api

    return commands_api.is_final_attempt(*args, **kwargs)


def apply_pending_call_outcomes(*args: Any, **kwargs: Any) -> Any:
    import commands_api

    return commands_api.apply_pending_call_outcomes(*args, **kwargs)


def _record_send_bookkeeping(*args: Any, **kwargs: Any) -> Any:
    import commands_api

    return commands_api._record_send_bookkeeping(*args, **kwargs)


async def _execute_command_job(payload: dict[str, Any], reporter) -> dict[str, Any]:
    command_type = CommandType(payload["command_type"])
    target = dict(payload.get("target") or {})
    draft = dict(payload.get("draft") or {})
    tenant_id = str(reporter.job["tenant_id"])
    ctx = TenantContext(agent_id="command-worker", tenant_id=tenant_id, role=Role.PLATFORM_ADMIN)
    command_id = str(payload["command_id"])

    # A process crash between provider submission and acknowledgement leaves an
    # `executing` row.  Re-sending could duplicate an email/call, so a new lease
    # moves it to manual reconciliation instead of guessing.
    async with tenant_tx(ctx) as conn:
        command = await conn.fetchrow(
            "SELECT * FROM command_executions WHERE id=$1::uuid FOR UPDATE", command_id
        )
        if command is None:
            raise RuntimeError("command execution row not found")
        if command["state"] == "succeeded":
            if command_type is CommandType.CALL and command["provider_reference"]:
                await conn.execute(
                    """
                    INSERT INTO live_call_sessions (
                        tenant_id,command_id,contact_id,client_id,lead_id,consent_recorded,
                        consent_basis,transcript_status,provider_call_id,created_by
                    ) VALUES ($1::uuid,$2::uuid,$3::uuid,$4::uuid,$5::uuid,false,
                              'awaiting_explicit_live_transcription_consent',
                              'pending',$6,$7)
                    ON CONFLICT (command_id) WHERE command_id IS NOT NULL DO NOTHING
                    """,
                    tenant_id,
                    command_id,
                    target.get("contact_id"),
                    target.get("client_id"),
                    target.get("lead_id"),
                    command["provider_reference"],
                    reporter.job.get("created_by") or "command-worker",
                )
            return {
                "provider": command["provider"],
                "reference": command["provider_reference"],
                "status": "already_submitted",
                "detail": {},
            }
        if command["state"] == "executing":
            await conn.execute(
                """
                UPDATE command_executions
                   SET state='reconciliation_required',
                       reconciliation_reason='Worker lease ended during provider submission; duplicate send suppressed.',
                       updated_at=now()
                 WHERE id=$1::uuid
                """,
                command_id,
            )
            return {
                "provider": command["provider"],
                "reference": command["provider_reference"],
                "status": "reconciliation_required",
                "detail": {"duplicate_submission_suppressed": True},
            }
        job_approval = reporter.job.get("approval_id")
        if job_approval and command["approval_id"] and str(job_approval) != str(command["approval_id"]):
            # Built from an earlier draft whose approval an edit replaced (24.1):
            # never send it, and never retry it.
            superseded = RuntimeError("this job's approval was replaced by an edit; not sent")
            superseded.job_terminal = True
            superseded.job_error_code = "APPROVAL_SUPERSEDED"
            raise superseded
        if command["state"] == "cancelled":
            # Cancelled (withdrawn, offboarded, or its person erased by a
            # deletion request, 0182): retrying cannot make it sendable, and a
            # retried job would sit in the dead-letter queue holding its payload.
            cancelled = RuntimeError("command is not executable from state cancelled; not sent")
            cancelled.job_terminal = True
            cancelled.job_error_code = "COMMAND_CANCELLED"
            raise cancelled
        if command["state"] not in {"queued", "failed"}:
            raise RuntimeError(f"command is not executable from state {command['state']}")
        await conn.execute(
            """
            UPDATE command_executions
               SET state='executing',provider='pending',last_error=NULL,
                   reconciliation_reason=NULL,updated_at=now()
             WHERE id=$1::uuid
            """,
            command_id,
        )

    # `ctx` is the job runner ("command-worker"), not a person. Everything
    # keyed per agent — the business number a text goes out from, the verified
    # caller ID a call shows — belongs to the agent who staged the command.
    # Looking those up as "command-worker" found nobody's route, so every
    # approved call failed "Connect and verify your business number" and every
    # Telnyx text "connect and finish setting up text messages", for agents
    # who had done exactly that (found by the killer-demo run, 2026-10-04).
    # The email branch already resolved its sender this way.
    owner_ctx = TenantContext(
        agent_id=str(command["created_by"] or "command-worker"),
        tenant_id=tenant_id,
        role=Role.PLATFORM_ADMIN,
    )

    await reporter.progress(15, "compliance check")
    # A gate that cannot decide on the job's last attempt is recorded as not
    # sent (OutreachUndecided), not as "retrying" on a dead-lettered job.
    final_attempt = is_final_attempt(reporter.job)
    # The Google account a calendar event is created on: the job's creator,
    # who approved it. Checked as an active member before anything is sent
    # (_requester_may_contact) and used as the token's label below: one value.
    calendar_account = str(reporter.job.get("created_by") or "")
    submission_started = False
    # Assigned only by a provider call that returned: every branch below sets
    # it from the adapter's result and nothing else. A failure after that point
    # is never "not sent" (see _provider_submission_is_uncertain).
    provider_result = None
    try:
        # Approved while the brokerage was entitled is not enough: a send
        # queued (or scheduled) before the subscription lapsed must not go out
        # after it (F18.07, C3.4). Terminal — see billing.NotEntitled.
        refusal = await billing.entitlement_refusal(ctx)
        if refusal is not None:
            raise billing.NotEntitled(f"Not sent: {refusal[1]}")
        reasons: list[str] = []
        if not await _requester_may_contact(tenant_id, command, reasons=reasons,
                                            calendar_account=calendar_account):
            # Terminal (L09-12): reactivating the account or handing the
            # record back later must not fire it unseen.
            if SENDER_NOT_A_MEMBER in reasons:
                # The requester may send, but the message would go out under
                # a departed person's number, caller ID, mailbox or calendar.
                raise SenderNotAMember(CALENDAR_SENDER_NOT_A_MEMBER_MESSAGE
                                       if command_type is CommandType.CALENDAR
                                       else SENDER_NOT_A_MEMBER_MESSAGE)
            if NOT_A_MEMBER in reasons:
                raise RequesterMayNotContact(
                    "Not sent: the person who asked for this is not an active member of this "
                    "brokerage (suspended, deactivated or offboarded since it was staged, or never "
                    "had an account here). A member can stage it again if it should still go out."
                )
            raise RequesterMayNotContact(
                "Not sent: the person who asked for this can no longer contact this "
                "client or contact (reassigned, or access removed since it was approved). "
                "Stage it again if it should still go out."
            )
        destination_problem = await _destination_still_on_record(tenant_id, command_type, target)
        if destination_problem is not None:
            # The record changed since approval (26.4): the approved message is
            # not re-pointed at the new number or address, and not sent — nor
            # retried (terminal).
            raise DestinationNotOnRecord(f"Not sent: {destination_problem}")
        if command_type is CommandType.EMAIL:
            decision = await guard_outreach(
                ctx,
                channel=Channel.EMAIL,
                contact=str(target["email"]),
                state_code=target.get("state_code"),
                # Purpose: an approved free-text email is not classified, so strict (26.5);
                # the email gate does not read it (opt-out model, footer on every send).
                purpose=Purpose.MARKETING,
            )
            # not decided yet: the job retries (the last attempt says it was not sent)
            raise_if_deferred(decision, final_attempt=final_attempt)
            if not decision.allowed:
                raise RuntimeError("Outreach blocked: " + "; ".join(decision.blockers))
            # Commercial email basics (CAN-SPAM, RFC 8058): the approved body
            # goes out unchanged, followed by a fixed footer the draft cannot
            # edit — the brokerage's postal address (when set) and an
            # unsubscribe link — plus the one-click List-Unsubscribe headers.
            # Built before submission so a failure here is a definite "not sent".
            import commercial_email

            commercial = await commercial_email.prepare(
                tenant_id, recipient=str(target["email"]), body=str(draft.get("body") or "")
            )
            await reporter.progress(45, "submitting approved email")
            # One sender, chosen by configuration. SMTP is the default, so mail
            # leaves through a server the operator controls rather than any
            # third party's API.
            sender, credential_key = _resolve_email_provider()
            # ctx.agent_id is "command-worker" — the job runner, not the human
            # who drafted this. Their own SMTP identity and Reply-To only
            # resolve against the agent who actually wrote the draft.
            drafting_ctx = TenantContext(
                agent_id=str(command["created_by"] or "command-worker"),
                tenant_id=tenant_id,
                role=Role.PLATFORM_ADMIN,
            )
            # An agent's own SMTP identity (account_label=agent_id) wins over
            # the tenant-wide "default" one falls back to inside the query.
            raw, identity = await asyncio.gather(
                _load_provider_credential(
                    drafting_ctx, credential_key, account_label=drafting_ctx.agent_id
                ),
                load_agent_identity(drafting_ctx),
            )
            credentials = None
            if raw:
                malformed = (
                    f"Encrypted {credential_key.upper()} credential must be a JSON object"
                )
                try:
                    credentials = json.loads(raw)
                except (TypeError, ValueError) as exc:
                    raise ProviderConfigurationError(malformed) from exc
                if not isinstance(credentials, dict):
                    raise ProviderConfigurationError(malformed)
            reply_to = str(identity.get("public_email") or "").strip() or None
            # Only now can the provider have accepted anything: a failure
            # loading the sender, its credentials or the drafter's identity
            # above is a definite "not sent", not reconciliation_required.
            submission_started = True
            provider_result = await sender(
                {**draft, "target": target, "body": commercial.body},
                credentials=credentials,
                reply_to=reply_to,
                list_unsubscribe_url=commercial.unsubscribe_url,
            )
        elif command_type is CommandType.SMS:
            sms_purpose = declared_sms_purpose(command)
            decision = await guard_outreach(
                ctx,
                channel=Channel.SMS,
                contact=str(target["phone"]),
                state_code=str(target.get("state_code") or ""),
                tz_name=target.get("timezone"),
                # Purpose: what the approving person declared for THIS approval; undeclared,
                # or a mission / sequence / speed-to-lead text, is marketing (26.5).
                purpose=sms_purpose,
            )
            # not decided yet: the job retries (the last attempt says it was not sent)
            raise_if_deferred(decision, final_attempt=final_attempt)
            if not decision.allowed:
                raise RuntimeError("SMS blocked: " + "; ".join(decision.blockers))
            from messaging_provider import messaging_provider_name

            sms_provider = messaging_provider_name()
            if sms_provider == "telnyx":
                # Same-business-number messaging: the sender MUST be the
                # agent's own READY hosted number, never a client-supplied
                # from_number, and never a silent fallback to legacy Twilio
                # SMS — retries on a fallback provider could double-send.
                # 24.1-style: refused before submission_started, so the command
                # fails cleanly. Hosting alone is not carrier-ready (25.1): the
                # brokerage's approved 10DLC campaign and the committed
                # assignment of this exact sender are required too.
                from messaging_data import account_fingerprint, describe_blockers, messaging_send_readiness

                telnyx_raw = await _load_provider_credential(ctx, "telnyx")
                telnyx_credentials = None
                if telnyx_raw:
                    try:
                        telnyx_credentials = json.loads(telnyx_raw)
                    except (TypeError, ValueError):
                        pass
                # ...and the hosting must belong to the account this send uses.
                readiness = await messaging_send_readiness(
                    owner_ctx, provider="telnyx", account=account_fingerprint(telnyx_credentials))
                if not readiness["ready"]:
                    raise ProviderConfigurationError(
                        "Text message blocked: " + describe_blockers(readiness["blockers"]) + "."
                    )
                await reporter.progress(45, "submitting approved text message")
                from messaging_provider import get_messaging_provider

                sender_number = str(readiness["sender"])
                adapter = get_messaging_provider("telnyx")
                submission_started = True  # only the provider call can have sent it
                provider_result = await adapter.send_message(
                    to=str(target["phone"]),
                    from_=sender_number,
                    text=str(draft.get("body") or ""),
                    credentials=telnyx_credentials,
                )
                from messaging_data import record_outbound_message

                # Telnyx has the message. A failure to write our log row must
                # not turn a sent text into an error (and lose its id): the
                # command still records provider_reference below.
                try:
                    await record_outbound_message(
                        tenant_id=ctx.tenant_id,
                        agent_id=owner_ctx.agent_id,
                        contact_id=str(target.get("contact_id")) if target.get("contact_id") else None,
                        client_id=str(target.get("client_id")) if target.get("client_id") else None,
                        provider="telnyx",
                        provider_message_id=provider_result.reference,
                        from_e164=sender_number,
                        to_e164=str(target["phone"]),
                        body=str(draft.get("body") or ""),
                    )
                except Exception:  # noqa: BLE001 - logged; the send itself succeeded
                    logger.exception("SMS %s sent but its log row failed to write", provider_result.reference)
            else:
                twilio_raw = await _load_provider_credential(ctx, "twilio")
                twilio_credentials = None
                if twilio_raw:
                    try:
                        twilio_credentials = json.loads(twilio_raw)
                    except (TypeError, ValueError) as exc:
                        raise ProviderConfigurationError(
                            "Encrypted Twilio credential must be a JSON object"
                        ) from exc
                    if not isinstance(twilio_credentials, dict):
                        raise ProviderConfigurationError(
                            "Encrypted Twilio credential must be a JSON object"
                        )
                submission_started = True
                provider_result = await send_twilio_sms(
                    {**draft, "target": target}, credentials=twilio_credentials
                )
        elif command_type is CommandType.CALL:
            decision = await guard_outreach(
                ctx,
                channel=Channel.VOICE,
                contact=str(target["phone"]),
                state_code=str(target.get("state_code") or ""),
                tz_name=target.get("timezone"),
                # Purpose: an approved AI call is not classified, so strict (26.5); AI voice
                # needs documented written consent whatever it says.
                purpose=Purpose.MARKETING,
            )
            # not decided yet: the job retries (the last attempt says it was not sent)
            raise_if_deferred(decision, final_attempt=final_attempt)
            if not decision.allowed:
                raise RuntimeError("Call blocked: " + "; ".join(decision.blockers))
            # Neoh places the call, but the client must see the agent's own
            # verified business number — that is the entire point of the
            # "use my existing business number" flow
            # (telephony_routes.voice_caller_id_e164). get_verified_caller_id
            # returns a number only when Twilio has actually confirmed it
            # (outbound_verification_status == 'verified'); anything else —
            # no route connected, pending, failed — must FAIL CLOSED, before
            # any provider submission is attempted (submission_started stays
            # False here so this is recorded as a clean 'failed' command, not
            # 'reconciliation_required'). A caller ID is never fabricated,
            # never "close enough", and never silently substituted with a
            # platform/env Twilio number: an unverified agent cannot place
            # calls under this path at all.
            from inbound_voice import get_telephony_route, get_verified_caller_id

            verified_caller_id = await get_verified_caller_id(owner_ctx)
            if not verified_caller_id:
                raise RuntimeError(
                    "Call blocked: Connect and verify your business number "
                    "before placing calls."
                )
            call_route = await get_telephony_route(owner_ctx)
            call_provider = str((call_route or {}).get("provider") or "twilio")
            if call_provider == "plivo":
                # Plivo is a distinct carrier, never a silent fallback for a
                # failed Twilio submission and vice versa — mixing providers
                # mid-flow risks placing the same approved call twice. The
                # route's own recorded provider decides the rail; there is no
                # try-Plivo-then-Twilio chain here.
                await reporter.progress(45, "placing approved call")
                plivo_raw = await _load_provider_credential(ctx, "plivo")
                plivo_credentials = None
                if plivo_raw:
                    try:
                        plivo_credentials = json.loads(plivo_raw)
                    except (TypeError, ValueError):
                        pass
                base = os.getenv("ORACLE_PUBLIC_BASE_URL", "").rstrip("/")
                if not base:
                    raise ProviderConfigurationError(
                        "ORACLE_PUBLIC_BASE_URL is not set — Plivo answer_url is unavailable"
                    )
                from plivo_call_handler import (
                    PLIVO_CORRELATION_PARAM,
                    ensure_plivo_call_state_available,
                    initialize_outbound_plivo_call_state,
                    record_outbound_plivo_reference,
                )
                from telephony_api import (
                    PLIVO_OUTBOUND_ANSWER_PATH,
                    PLIVO_OUTBOUND_STATUS_PATH,
                )
                from voice_provider import get_voice_provider

                adapter = get_voice_provider("plivo")
                await ensure_plivo_call_state_available()
                account_id = str(
                    (plivo_credentials or {}).get("auth_id")
                    or os.getenv("PLIVO_AUTH_ID", "")
                )
                # Neoh's OWN reference for this call, carried in the callback
                # URLs and stored BEFORE the call exists. Plivo's create
                # response came back with no request id on both real staging
                # calls (2026-10-04, 2026-10-06: fields api_id + message only),
                # so a call keyed on that id had no state and its answer webhook
                # refused it as "unmanaged". The URL is covered by the V3
                # signature, so the reference cannot be forged onto a webhook.
                from call_briefing import briefing_from_draft, on_behalf_of as _on_behalf_of

                on_behalf_of = ""
                try:
                    # load_agent_identity is the module-level import: a local
                    # import here made the name local to this whole function,
                    # so the email branch above raised UnboundLocalError.
                    on_behalf_of = _on_behalf_of(await load_agent_identity(owner_ctx), owner_ctx.agent_id)
                except Exception:  # noqa: BLE001 - the call still carries its approved reason
                    logger.warning("agent identity unavailable for a call briefing", exc_info=True)
                correlation = str(uuid.uuid4())
                await initialize_outbound_plivo_call_state(
                    correlation,
                    str(target.get("phone") or ""),
                    tenant_id=ctx.tenant_id,
                    account_id=account_id,
                    # Every approved field that says why, about what and
                    # from whom (34.3): not only the chat tool's `reason`.
                    briefing=briefing_from_draft(draft, on_behalf_of=on_behalf_of),
                )
                ref_query = f"?{PLIVO_CORRELATION_PARAM}={correlation}"
                # Only the carrier call can have placed it: a failure loading
                # credentials or writing the call state above is "not placed".
                submission_started = True
                provider_result = await adapter.place_call(
                    to_number=str(target.get("phone") or ""),
                    from_number=verified_caller_id,
                    # Imported, not re-typed: these URLs were once written as
                    # /api/commands/… — a path with no route — so every
                    # outbound Plivo call fetched a 404 for its instructions.
                    answer_url=f"{base}{PLIVO_OUTBOUND_ANSWER_PATH}{ref_query}",
                    status_callback_url=f"{base}{PLIVO_OUTBOUND_STATUS_PATH}{ref_query}",
                    credentials=plivo_credentials,
                    correlation_ref=correlation,
                )
                try:
                    await record_outbound_plivo_reference(correlation, provider_result.reference)
                except Exception:
                    await adapter.abort_call(
                        provider_result.reference, credentials=plivo_credentials
                    )
                    raise
            else:
                twilio_raw = await _load_provider_credential(ctx, "twilio")
                twilio_credentials = None
                if twilio_raw:
                    try:
                        twilio_credentials = json.loads(twilio_raw)
                    except (TypeError, ValueError):
                        pass
                twilio_credentials = {
                    **(twilio_credentials or {}),
                    "from_number": verified_caller_id,
                }
                try:
                    from twilio_call_handler import (
                        ensure_twilio_call_state_available,
                        initialize_outbound_twilio_correlation,
                        initialize_twilio_call_state,
                    )

                    from command_providers import whole_twilio_credential

                    await ensure_twilio_call_state_available()
                    # The account place_twilio_call dials with: the brokerage's
                    # own credential whole, else the platform's (PR #182 review).
                    account_sid = whole_twilio_credential(twilio_credentials)[0]["account_sid"]
                    # The call's state exists BEFORE Twilio is asked for it
                    # (external audit 24.2). The answer webhook used to wait at
                    # most 5 s for state keyed on the CallSid, which exists only
                    # once the create call returns: a slow response or a paused
                    # worker hung up on an approved call as "unmanaged".
                    twilio_correlation = str(uuid.uuid4())
                    try:
                        await initialize_outbound_twilio_correlation(
                            twilio_correlation,
                            str(target.get("phone") or ""),
                            tenant_id=ctx.tenant_id,
                            account_sid=account_sid,
                            command_id=command_id,
                        )
                    except ValueError as exc:
                        # No usable Twilio account: a configuration error, so
                        # the custom call fallback below still applies.
                        raise ProviderConfigurationError(f"Twilio is not configured: {exc}") from exc
                    # From here a call may exist at Twilio even if no answer
                    # comes back: a timeout or dropped response must become
                    # reconciliation_required, never a clean "failed" that the
                    # job retries into a second call (resilience drill 2026-10-02).
                    submission_started = True
                    provider_result = await place_twilio_call(
                        {**draft, "target": target}, credentials=twilio_credentials,
                        correlation=twilio_correlation,
                    )
                    try:
                        await initialize_twilio_call_state(
                            provider_result.reference,
                            str(target.get("phone") or ""),
                            tenant_id=ctx.tenant_id,
                            account_sid=account_sid,
                            correlation=twilio_correlation,
                            keep_existing=True,
                        )
                    except Exception:
                        # An early answer may already manage this call under
                        # its CallSid (24.2): hang up only a call nothing manages.
                        from twilio_call_handler import load_twilio_call_state

                        try:
                            managed = await load_twilio_call_state(provider_result.reference)
                        except Exception:  # noqa: BLE001
                            managed = None
                        if managed is None:
                            await abort_twilio_call(
                                provider_result.reference,
                                credentials=twilio_credentials,
                            )
                            raise
                        logger.warning("Twilio call %s already managed by its early-bound state; worker state write skipped",
                                       provider_result.reference, exc_info=True)
                except ProviderConfigurationError:
                    # Never a second rail once Twilio returned a call: that
                    # would place the same approved call twice.
                    if provider_result is not None or not os.getenv("ORACLE_CUSTOM_CALL_API_URL", "").strip():
                        raise
                    # A custom call URL is configured as the fallback; let its own
                    # ProviderConfigurationError (if any) propagate instead of
                    # Twilio's, since it is the error that actually applies.
                    submission_started = True
                    provider_result = await place_custom_http_call(
                        {**draft, "target": target}
                    )
        else:
            await reporter.progress(45, "creating approved calendar event")
            event_draft = dict(draft)
            event = dict(event_draft.get("event") or {})
            # Google accepts caller-supplied base32hex event IDs.  A retry then
            # conflicts with the same event instead of creating a duplicate.
            event.setdefault(
                "id",
                hashlib.sha256(command_id.encode("utf-8")).hexdigest()[:32].replace("f", "v"),
            )
            event_draft["event"] = event
            google_token = await _load_google_access_token(
                ctx,
                account_label=calendar_account,
            )
            submission_started = True
            provider_result = await create_google_calendar_event(
                event_draft, access_token=google_token
            )
    except Exception as exc:
        # A certain failure is recorded 'failed' and re-raised, so the job
        # worker sees it: a recovery-mode refusal is dead-lettered as
        # RECOVERY_MODE_BLOCKED and a ProviderRefusedBeforeSend is terminal,
        # instead of the success-shaped "reconciliation_required" result below.
        uncertain = _provider_submission_is_uncertain(
            submission_started, exc, provider_returned=provider_result is not None
        )
        try:
            async with tenant_tx(ctx) as conn:
                await conn.execute(
                    """
                    UPDATE command_executions
                       SET state=$3,last_error=$2,
                           provider=CASE WHEN $3='failed' THEN NULL ELSE provider END,
                           reconciliation_reason=CASE WHEN $3='reconciliation_required'
                               THEN 'Provider submission began but no acknowledgement was received; duplicate retry suppressed.'
                               ELSE NULL END,
                           updated_at=now()
                     WHERE id=$1::uuid AND state='executing'
                    """,
                    command_id,
                    str(exc)[:2_000],
                    "reconciliation_required" if uncertain else "failed",
                )
        except Exception:
            # This write is the ONLY record that the command failed. If it is
            # lost the row stays state='executing' forever, carrying no
            # last_error, and — in the uncertain branch below — this function
            # still returns a success-shaped dict. Swallowing it silently left
            # an operator with a permanently stuck command and no trace of
            # either failure. Log both: the write that failed, and the original
            # provider error it was trying to record.
            logger.exception(
                "command %s failed and its failure could not be recorded; "
                "the row remains 'executing'. Original error: %s",
                command_id,
                exc,
            )
        if uncertain:
            return {
                "provider": None,
                "reference": None,
                "status": "reconciliation_required",
                "detail": {"duplicate_submission_suppressed": True},
            }
        raise

    await reporter.progress(80, "recording provider acknowledgement")
    recorded = False
    for attempt in range(3):
        try:
            async with tenant_tx(ctx) as conn:
                await conn.execute(
                    """
                    UPDATE command_executions
                       SET state='succeeded',provider=$2,provider_reference=$3,
                           provider_submitted_at=now(),last_error=NULL,updated_at=now()
                     WHERE id=$1::uuid
                    """,
                    command_id,
                    provider_result.provider,
                    provider_result.reference,
                )
                if command_type is CommandType.CALL:
                    await conn.execute(
                        """
                        INSERT INTO live_call_sessions (
                            tenant_id,command_id,contact_id,client_id,lead_id,consent_recorded,
                            consent_basis,transcript_status,provider_call_id,created_by
                        ) VALUES ($1::uuid,$2::uuid,$3::uuid,$4::uuid,$5::uuid,false,
                                  'awaiting_explicit_live_transcription_consent',
                                  'pending',$6,$7)
                        ON CONFLICT (command_id) WHERE command_id IS NOT NULL DO NOTHING
                        """,
                        tenant_id,
                        command_id,
                        target.get("contact_id"),
                        target.get("client_id"),
                        target.get("lead_id"),
                        provider_result.reference,
                        reporter.job.get("created_by") or "command-worker",
                    )
            recorded = True
            break
        except Exception:
            if attempt < 2:
                await asyncio.sleep(0.25 * (2**attempt))
    if not recorded:
        # The provider may have accepted the action; never retry it blindly.
        raise RuntimeError("provider acknowledgement could not be persisted; manual reconciliation required")
    if command_type is CommandType.CALL and provider_result.reference:
        # A carrier status that beat the session row has been waiting (24.4).
        try:
            await apply_pending_call_outcomes([str(provider_result.reference)])
        except Exception:  # noqa: BLE001 - the sweep applies it later
            logger.warning("waiting call outcomes not applied for %s", provider_result.reference, exc_info=True)
    # The acknowledgement above is the one write that must not be lost. What
    # follows is bookkeeping that makes the send visible to the intelligence
    # layer, and it is deliberately OUTSIDE the retry loop and best-effort: a
    # failure here is logged, never raised, and can neither re-run the
    # acknowledgement nor turn a delivered message into a failed job.
    await _record_send_bookkeeping(
        ctx,
        command_id=command_id,
        command_type=command_type,
        target=target,
        draft=draft,
        provider_result=provider_result,
        actor=str(reporter.job.get("created_by") or "") or None,
    )
    await ledger.record(
        category=AuditCategory.AI_PHONE_CALL
        if command_type is CommandType.CALL
        else AuditCategory.USER_STATE_CHANGE,
        action=f"approved_{command_type.value.lower()}_submitted",
        tenant_id=tenant_id,
        user_id=str(reporter.job.get("created_by") or "command-worker"),
        target_id=command_id,
        metadata={
            "provider": provider_result.provider,
            "provider_reference": provider_result.reference,
            "approval_id": reporter.job.get("approval_id"),
        },
    )
    return provider_result.as_dict()

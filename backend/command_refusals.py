"""What a send refusal is: the terminal errors and the reason codes and
messages the command pipeline uses when an approved send may no longer go out
(moved out of commands_api in external audit 35-02, slice 11, verbatim; no
behaviour change).

DestinationNotOnRecord (the approved destination changed), RequesterMayNotContact
and SenderNotAMember (L09-12) are raised by commands_api's checks and caught by
the command executor (command_job_executor) and by the job runner through
job_terminal / job_error_code. They live here, in a module with no imports,
so that commands_api and command_job_executor share the very same classes and
strings without importing each other at load time. commands_api re-exports
every name, so commands_api.X is command_refusals.X.
"""


class DestinationNotOnRecord(RuntimeError):
    """At execution: the approved destination is no longer what the record
    holds. Terminal — retrying could send once the record changes back, after
    the requester was told it was not sent (26.4 review)."""

    job_terminal = True
    job_error_code = "DESTINATION_CHANGED"


class RequesterMayNotContact(RuntimeError):
    """At execution: the person (or pipeline) who asked for this send may no
    longer make it — no longer an active member of the brokerage, or no
    longer able to reach the record. Terminal, like an opt-out: a retry could
    send once the account is reactivated or the record handed back, after the
    requester was told it was not sent (L09-12)."""

    job_terminal = True
    job_error_code = "REQUESTER_NOT_AUTHORIZED"


class SenderNotAMember(RequesterMayNotContact):
    """At execution: the person whose identity the message would go out under
    is no longer an active member of the brokerage, although the approval's
    requester may still be. For a text, call or email that is the command's
    created_by (their business number or verified caller ID, their SMTP
    identity and Reply-To; an edit makes the editor the requester, the draft
    still carries its creator). For a calendar event it is the job's creator,
    whose Google account the invitation is created on and sent from. Terminal,
    never a send under a departed person's name (L09-12)."""

    job_error_code = "SENDER_NOT_A_MEMBER"


#: Why requester_contact_refusal said no.
NOT_A_MEMBER = "not_a_member"
NO_RECORD_ACCESS = "no_record_access"
#: Why _requester_may_contact said no when the requester passed: the identity
#: the action goes out under (the creator's, or for a calendar event the
#: approving job creator's Google account) is a person who is no longer an
#: active member.
SENDER_NOT_A_MEMBER = "sender_not_a_member"
SENDER_NOT_A_MEMBER_MESSAGE = ("Not sent: this draft's sender is no longer an active member; "
                               "create it again from your own account.")
CALENDAR_SENDER_NOT_A_MEMBER_MESSAGE = (
    "Not sent: the person whose Google Calendar this event would be created on (who approved it) "
    "is no longer an active member; stage it again and approve it from your own account.")

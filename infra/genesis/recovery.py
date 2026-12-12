"""Policy-only rehearsal. Never invokes a provider or modifies a server."""
from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class Incident:
    kind: str
    automatic: bool
    overflow_approved: bool
    lease_fenced: bool
    hourly_limit: Decimal
    quoted_hourly_cost: Decimal | None
    cloud_healthy: bool


def plan(i: Incident) -> str:
    if i.kind not in {'node','power','network','thermal','cloud'}:
        raise ValueError('unknown incident')
    if i.kind == 'cloud' or not i.cloud_healthy:
        return 'escalate_control_plane'
    if not i.automatic:
        return 'await_operator'
    if not i.lease_fenced:
        return 'wait_for_fencing'
    if (i.overflow_approved and i.quoted_hourly_cost is not None
            and i.hourly_limit.is_finite() and i.quoted_hourly_cost.is_finite()
            and Decimal('0') < i.quoted_hourly_cost <= i.hourly_limit):
        return 'eligible_for_cloud_review'
    return 'hold_durable_queue'

"""Order status as a pure function of time (TRD §6, D-2). No clock, no DB, no background job.

Timeline in *simulated* minutes after `placed_at`:
    0 .. 1            PLACED
    1 .. 3            ACCEPTED
    3 .. prep         PREPARING
    prep .. prep+ride OUT_FOR_DELIVERY
    after that        DELIVERED
A cancelled order is CANCELLED forever, whatever `now` is.

`sim_speed` squeezes the timeline for demos: real seconds * sim_speed = simulated seconds.
With 1 the order runs in real time; with 10, ten simulated minutes pass per real minute.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

ACCEPT_AFTER_MIN = 1
PREPARE_AFTER_MIN = 3


class OrderStatus(StrEnum):
    PLACED = "PLACED"
    ACCEPTED = "ACCEPTED"
    PREPARING = "PREPARING"
    OUT_FOR_DELIVERY = "OUT_FOR_DELIVERY"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


# The only statuses an order can still be cancelled from.
CANCELLABLE = (OrderStatus.PLACED, OrderStatus.ACCEPTED)


@dataclass(frozen=True)
class SimResult:
    status: OrderStatus
    next_change_at: datetime | None  # when the status will next change; None once it is final


def compute_status(
    placed_at: datetime,
    cancelled_at: datetime | None,
    prep_min: int,
    travel_min: int,
    now: datetime,
    sim_speed: float = 1.0,
) -> SimResult:
    if cancelled_at is not None:
        return SimResult(OrderStatus.CANCELLED, None)
    # Real prep times are 10+ minutes; max() only keeps the boundaries in order for odd inputs.
    prepared_at = max(prep_min, PREPARE_AFTER_MIN)
    boundaries = [
        (ACCEPT_AFTER_MIN, OrderStatus.ACCEPTED),
        (PREPARE_AFTER_MIN, OrderStatus.PREPARING),
        (prepared_at, OrderStatus.OUT_FOR_DELIVERY),
        (prepared_at + travel_min, OrderStatus.DELIVERED),
    ]
    elapsed_sim_min = (now - placed_at).total_seconds() * sim_speed / 60
    status = OrderStatus.PLACED
    for start_min, next_status in boundaries:
        if elapsed_sim_min < start_min:
            real_seconds = start_min * 60 / sim_speed
            return SimResult(status, placed_at + timedelta(seconds=real_seconds))
        status = next_status
    return SimResult(status, None)

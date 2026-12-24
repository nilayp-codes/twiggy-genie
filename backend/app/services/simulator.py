"""Order status as a pure function of time (TRD §6, D-2). No clock, no DB, no background job.

Timeline in *simulated* minutes after `placed_at`:
    0 .. 1            PLACED
    1 .. 3            ACCEPTED
    3 .. prep         PREPARING
    prep .. prep+ride OUT_FOR_DELIVERY
    after that        DELIVERED
A cancelled order is CANCELLED forever, whatever `now` is.

`sim_speed` squeezes only the part after the cancel window (D-19). PLACED and ACCEPTED always
take real minutes, so the order can be cancelled for a real 3 minutes at any speed. After minute 3
the clock runs `sim_speed` times faster: with 10, ten simulated minutes pass per real minute.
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
    elapsed_sim_min = _real_to_sim_min((now - placed_at).total_seconds() / 60, sim_speed)
    status = OrderStatus.PLACED
    for start_min, next_status in boundaries:
        if elapsed_sim_min < start_min:
            real_min = _sim_to_real_min(start_min, sim_speed)
            return SimResult(status, placed_at + timedelta(minutes=real_min))
        status = next_status
    return SimResult(status, None)


def delivers_at(placed_at: datetime, prep_min: int, travel_min: int, sim_speed: float = 1.0) -> datetime:
    """When an order that is not cancelled arrives: the last boundary of compute_status."""
    total = max(prep_min, PREPARE_AFTER_MIN) + travel_min
    return placed_at + timedelta(minutes=_sim_to_real_min(total, sim_speed))


def _real_to_sim_min(real_min: float, sim_speed: float) -> float:
    # Until the cancel window closes, 1 real minute = 1 simulated minute; after it, sim_speed.
    if real_min <= PREPARE_AFTER_MIN:
        return real_min
    return PREPARE_AFTER_MIN + (real_min - PREPARE_AFTER_MIN) * sim_speed


def _sim_to_real_min(sim_min: float, sim_speed: float) -> float:
    """Inverse of _real_to_sim_min, used to say when the next status change happens."""
    if sim_min <= PREPARE_AFTER_MIN:
        return sim_min
    return PREPARE_AFTER_MIN + (sim_min - PREPARE_AFTER_MIN) / sim_speed

from datetime import UTC, datetime, timedelta

import pytest

from app.services.simulator import CANCELLABLE, OrderStatus, compute_status

T0 = datetime(2026, 12, 21, 12, 0, 0, tzinfo=UTC)
PREP, RIDE = 20, 15  # simulated minutes: delivered at 35


def status_at(seconds: float, speed: float = 1.0, cancelled_at: datetime | None = None) -> OrderStatus:
    return compute_status(T0, cancelled_at, PREP, RIDE, T0 + timedelta(seconds=seconds), speed).status


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (0, OrderStatus.PLACED),
        (59, OrderStatus.PLACED),
        (60, OrderStatus.ACCEPTED),  # boundary: exactly 1 min
        (179, OrderStatus.ACCEPTED),
        (180, OrderStatus.PREPARING),  # exactly 3 min
        (20 * 60 - 1, OrderStatus.PREPARING),
        (20 * 60, OrderStatus.OUT_FOR_DELIVERY),  # exactly prep
        (35 * 60 - 1, OrderStatus.OUT_FOR_DELIVERY),
        (35 * 60, OrderStatus.DELIVERED),  # exactly prep + ride
        (10_000_000, OrderStatus.DELIVERED),
        (-30, OrderStatus.PLACED),  # a clock a little behind the order's timestamp
    ],
)
def test_every_status_boundary(seconds: float, expected: OrderStatus) -> None:
    assert status_at(seconds) == expected


def test_next_change_time_points_at_the_next_boundary() -> None:
    def nxt(seconds: float) -> datetime | None:
        return compute_status(T0, None, PREP, RIDE, T0 + timedelta(seconds=seconds)).next_change_at

    assert nxt(0) == T0 + timedelta(minutes=1)
    assert nxt(60) == T0 + timedelta(minutes=3)
    assert nxt(180) == T0 + timedelta(minutes=20)
    assert nxt(20 * 60) == T0 + timedelta(minutes=35)
    assert nxt(35 * 60) is None  # DELIVERED is final


def test_cancelled_stays_frozen_at_any_time() -> None:
    cancelled = T0 + timedelta(seconds=30)
    for seconds in (0, 30, 90, 600, 5000, 10_000_000):
        result = compute_status(T0, cancelled, PREP, RIDE, T0 + timedelta(seconds=seconds))
        assert result.status == OrderStatus.CANCELLED
        assert result.next_change_at is None


def test_sim_speed_scales_the_whole_timeline() -> None:
    # speed 10: boundaries come 10x sooner: 6 s, 18 s, 120 s, 210 s
    assert status_at(5.9, speed=10) == OrderStatus.PLACED
    assert status_at(6, speed=10) == OrderStatus.ACCEPTED
    assert status_at(18, speed=10) == OrderStatus.PREPARING
    assert status_at(120, speed=10) == OrderStatus.OUT_FOR_DELIVERY
    assert status_at(209, speed=10) == OrderStatus.OUT_FOR_DELIVERY
    assert status_at(210, speed=10) == OrderStatus.DELIVERED  # 3.5 real minutes in total
    nxt = compute_status(T0, None, PREP, RIDE, T0, 10).next_change_at
    assert nxt == T0 + timedelta(seconds=6)


def test_same_inputs_always_give_the_same_answer() -> None:
    now = T0 + timedelta(minutes=7)
    assert compute_status(T0, None, PREP, RIDE, now) == compute_status(T0, None, PREP, RIDE, now)


def test_zero_travel_goes_straight_from_preparing_to_delivered() -> None:
    result = compute_status(T0, None, 10, 0, T0 + timedelta(minutes=10))
    assert result.status == OrderStatus.DELIVERED


def test_a_prep_time_below_three_minutes_keeps_the_order_sane() -> None:
    assert compute_status(T0, None, 1, 5, T0 + timedelta(minutes=2)).status == OrderStatus.ACCEPTED
    assert compute_status(T0, None, 1, 5, T0 + timedelta(minutes=3)).status == OrderStatus.OUT_FOR_DELIVERY


def test_only_placed_and_accepted_are_cancellable() -> None:
    assert set(CANCELLABLE) == {OrderStatus.PLACED, OrderStatus.ACCEPTED}

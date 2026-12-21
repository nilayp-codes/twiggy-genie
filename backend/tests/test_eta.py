import pytest

from app.services.eta import eta_min, haversine_km, travel_min


def test_one_degree_of_latitude_is_about_111_km() -> None:
    assert haversine_km(12.0, 77.0, 13.0, 77.0) == pytest.approx(111.195, abs=0.01)


def test_same_point_is_zero_km() -> None:
    assert haversine_km(18.5, 73.8, 18.5, 73.8) == 0.0


@pytest.mark.parametrize(
    ("km", "minutes"),
    [
        (0.0, 0),
        (0.1, 1),  # any distance rounds up to a whole minute
        (3.0, 10),  # exactly 10: float noise must not push this to 11
        (3.1, 11),
        (111.195, 371),  # 370.65 -> 371
    ],
)
def test_travel_minutes_round_up_at_18_kmph(km: float, minutes: int) -> None:
    assert travel_min(km) == minutes


def test_eta_is_prep_plus_travel_plus_five_minute_buffer() -> None:
    assert eta_min(prep_minutes=20, distance_km=3.0) == 20 + 10 + 5
    # Known pair: one degree of latitude apart.
    km = haversine_km(12.0, 77.0, 13.0, 77.0)
    assert eta_min(prep_minutes=20, distance_km=km) == 20 + 371 + 5

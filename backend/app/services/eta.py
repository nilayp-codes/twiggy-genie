"""Delivery ETA (TRD §5). Pure maths, no DB.

ETA = prep minutes + travel minutes + pickup buffer.
Travel minutes = ceil(straight-line km / speed * 60). Constants live in config.py.
"""

import math

from app.config import get_settings

EARTH_RADIUS_KM = 6371.0088


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance between two points, in km."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dlat = p2 - p1
    dlng = math.radians(lng2 - lng1)
    a = math.sin(dlat / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlng / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def travel_min(distance_km: float) -> int:
    """Whole minutes on the road, rounded up. 3 km at 18 km/h is exactly 10."""
    minutes = distance_km / get_settings().delivery_speed_kmph * 60
    # round() first: 3/18*60 can come out as 10.000000000000002, and ceil would say 11.
    return math.ceil(round(minutes, 6))


def eta_min(prep_minutes: int, distance_km: float) -> int:
    return prep_minutes + travel_min(distance_km) + get_settings().pickup_buffer_min

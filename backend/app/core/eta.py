"""Delivery ETA = slowest dish prep + pickup + travel from restaurant to address."""

import math

EARTH_RADIUS_KM = 6371.0
ROAD_FACTOR = 1.35  # straight-line to road distance
SPEED_KMPH = 22.0
PICKUP_MINUTES = 2.0


def distance_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    a = (
        math.sin((phi2 - phi1) / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(math.radians(lng2 - lng1) / 2) ** 2
    )
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def eta_minutes(prep_minutes: int, km: float) -> int:
    """Rounded up, so a "within 30 minutes" promise is never optimistic."""
    return math.ceil(prep_minutes + PICKUP_MINUTES + km * ROAD_FACTOR / SPEED_KMPH * 60)

"""Supported cities. Centres are the mean restaurant position per city in the dataset."""

from app.core.errors import DomainError, ErrorCode
from app.core.eta import distance_km

MAX_KM_FROM_CENTRE = 40.0

CITY_CENTRES: dict[str, tuple[float, float]] = {
    "Bengaluru": (12.96801, 77.5871),
    "Chennai": (13.06893, 80.27467),
    "Delhi": (28.62248, 77.21457),
    "Hyderabad": (17.38923, 78.48036),
    "Mumbai": (19.05897, 72.87822),
    "Pune": (18.51159, 73.87447),
}

_ALIASES = {"bangalore": "Bengaluru", "madras": "Chennai", "new delhi": "Delhi", "bombay": "Mumbai"}
_BY_KEY = {name.lower(): name for name in CITY_CENTRES} | _ALIASES


def normalize_city(value: str) -> str:
    try:
        return _BY_KEY[" ".join(value.lower().split())]
    except KeyError:
        raise DomainError(
            ErrorCode.UNKNOWN_CITY,
            f"Twiggy does not serve '{value}'. Cities: {', '.join(CITY_CENTRES)}.",
        ) from None


def resolve_location(city: str, lat: float | None, lng: float | None) -> tuple[float, float]:
    """Use the given position if it is really in the city, or the city centre if none is given."""
    centre = CITY_CENTRES[city]
    if lat is None or lng is None:
        return centre
    if distance_km(lat, lng, *centre) > MAX_KM_FROM_CENTRE:
        raise DomainError(ErrorCode.INVALID_LOCATION, f"That position is not in {city}.")
    return lat, lng

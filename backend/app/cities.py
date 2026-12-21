"""The six dataset cities, their centres, and friendly aliases."""

# Centres = mean of that city's restaurant coordinates in the dataset.
CITY_CENTRES: dict[str, tuple[float, float]] = {
    "Bengaluru": (12.968, 77.5871),
    "Mumbai": (19.059, 72.8782),
    "Delhi": (28.6225, 77.2146),
    "Hyderabad": (17.3892, 78.4804),
    "Chennai": (13.0689, 80.2747),
    "Pune": (18.5116, 73.8745),
}

_ALIASES = {
    "bangalore": "Bengaluru",
    "bombay": "Mumbai",
    "new delhi": "Delhi",
    "madras": "Chennai",
}
_BY_LOWER = {name.lower(): name for name in CITY_CENTRES}


def normalise_city(raw: str) -> str | None:
    """Return the canonical city name, or None if it is not one of the six."""
    key = " ".join(raw.strip().lower().split())
    if key in _BY_LOWER:
        return _BY_LOWER[key]
    return _ALIASES.get(key)

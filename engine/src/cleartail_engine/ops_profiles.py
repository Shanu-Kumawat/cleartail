"""Airport departure demand/capacity assumptions used by the queue model.

These are transparent engineering calibration values, not official airport or
ATC capacity declarations. They approximate departure banks and airfield scale
well enough for comparative cascade impact; responses must keep the
`PUBLISHED_ROTATION_MODEL` / model provenance labels visible.
"""

from __future__ import annotations

from .models import AirportOpsProfile

TRACKED_AIRPORTS = ("VIDP", "VILK", "VIAR", "VIJP", "VEPT", "VOBL", "VABB", "VOHS", "VOGO", "VOMM", "VECC")

_VALUES = {
    "VIDP": (40.0, 32.0),  # Delhi IGI: large multi-runway departure bank
    "VILK": (10.0, 6.0),
    "VIAR": (8.0, 5.0),
    "VIJP": (12.0, 8.0),
    "VEPT": (8.0, 5.0),
    "VOBL": (30.0, 23.0),
    "VABB": (32.0, 25.0),
    "VOHS": (26.0, 20.0),
    "VOGO": (10.0, 7.0),
    "VOMM": (22.0, 16.0),
    "VECC": (18.0, 13.0),
}

DEFAULT_AIRPORT_OPS = {
    icao: AirportOpsProfile(
        icao=icao,
        normal_departure_capacity_per_hr=capacity,
        peak_departure_demand_per_hr=demand,
    )
    for icao, (capacity, demand) in _VALUES.items()
}
# Keep the insertion order explicit and stable for fixture serialization.
DEFAULT_AIRPORT_OPS = {icao: DEFAULT_AIRPORT_OPS[icao] for icao in TRACKED_AIRPORTS}

_GENERIC = AirportOpsProfile(
    icao="GENERIC",
    normal_departure_capacity_per_hr=10.0,
    peak_departure_demand_per_hr=6.0,
)


def airport_ops_profile(icao: str) -> AirportOpsProfile:
    code = icao.upper()
    profile = DEFAULT_AIRPORT_OPS.get(code, _GENERIC)
    if profile.icao == code:
        return profile
    return AirportOpsProfile(
        icao=code,
        normal_departure_capacity_per_hr=profile.normal_departure_capacity_per_hr,
        peak_departure_demand_per_hr=profile.peak_departure_demand_per_hr,
        capacity_scale=profile.capacity_scale,
        demand_scale=profile.demand_scale,
        minimum_operating_visibility_m=profile.minimum_operating_visibility_m,
    )

"""METAR/RVR parser and Low Visibility Procedures (LVP) detector.

Owner: Person 1 (Core Physics Engine & Live Ingest)
"""

import re
from .models import AirportSnapshot

LVP_RVR_THRESHOLD_M = 550
_RVR_RE = re.compile(r"\bR\d{2}[LCR]?/(?:[PM])?(\d{4})")


def parse_rvr_meters(raw_metar: str) -> int | None:
    """Extract minimum Runway Visual Range (in meters) from a raw METAR string."""
    matches = [int(m) for m in _RVR_RE.findall(raw_metar)]
    return min(matches) if matches else None


def is_lvp_active(rvr_m: int) -> bool:
    """Return True when RVR drops below Indian CAT-II/III LVP minima (550m)."""
    return rvr_m < LVP_RVR_THRESHOLD_M


def parse_metar_snapshot(icao: str, raw_metar: str, source: str = "LIVE_NOAA") -> AirportSnapshot:
    """TODO (Person 1): Expand to parse prevailing visibility, ceiling, temp/dewpoint, and age."""
    rvr = parse_rvr_meters(raw_metar)
    effective_rvr = rvr if rvr is not None else 6000
    return AirportSnapshot(
        icao=icao.upper(),
        raw_metar=raw_metar,
        rvr_m=effective_rvr,
        visibility_m=effective_rvr,
        lvp_active=is_lvp_active(effective_rvr),
        source=source,
    )

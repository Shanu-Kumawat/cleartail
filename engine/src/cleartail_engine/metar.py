"""METAR/RVR parser and Low Visibility Procedures (LVP) detector.

Owner: Person 1 (Core Physics Engine & Live Ingest)
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from .models import AirportSnapshot, MetarObservation, RvrReading

LVP_RVR_THRESHOLD_M = 550
CAVOK_VISIBILITY_M = 9999
STATUTE_MILE_M = 1609.344
FT_TO_M = 0.3048

_REPORT_TYPE_RE = re.compile(r"^(METAR|SPECI|COR|AUTO|RTD)$")
_ICAO_RE = re.compile(r"^[A-Z]{4}$")
_TIME_RE = re.compile(r"^(\d{2})(\d{2})(\d{2})Z$")
_WIND_RE = re.compile(r"^(?:(\d{3})|(VRB))(\d{2,3})(?:G(\d{2,3}))?(KT|MPS|KMH)$")
_RVR_RE = re.compile(
    r"^R(?P<runway>\d{2}[LCRM]?)/"
    r"(?:(?P<missing>/{4,5})|(?P<lowmod>[PM])?(?P<low>\d{4})"
    r"(?:V(?P<highmod>[PM])?(?P<high>\d{4}))?)"
    r"(?P<trend>[NUD])?(?P<feet>FT)?$"
)
_CLOUD_RE = re.compile(r"^(FEW|SCT|BKN|OVC|VV)(\d{3}|/{3})(CB|TCU)?$")
_TEMP_RE = re.compile(r"^(M?\d{1,2})/(M?\d{1,2}|//)$")
_QNH_HPA_RE = re.compile(r"^Q(\d{4})$")
_QNH_INHG_RE = re.compile(r"^A(\d{4})$")
_US_VIS_RE = re.compile(r"^(M?)(\d+)SM$")
_US_VIS_FRAC_RE = re.compile(r"^(M?)(\d+)/(\d+)SM$")

# RVR extraction is intentionally broad here for backwards compatibility; detailed
# validation happens in _parse_rvr_reading.
_RVR_VALUE_RE = re.compile(r"\bR\d{2}[LCRM]?/(?:[PM])?(\d{4})")
_WX_DESCRIPTORS = {"MI", "BC", "PR", "DR", "BL", "SH", "TS", "FZ", "VC"}
_WX_PHENOMENA = {
    "DZ", "RA", "SN", "SG", "IC", "PL", "GR", "GS", "UP",
    "BR", "FG", "FU", "VA", "DU", "SA", "HZ", "PY",
    "PO", "SQ", "FC", "SS", "DS",
}


def _parse_signed_temp(token: str) -> float:
    return -float(token[1:]) if token.startswith("M") else float(token)


def _wind_kt(speed: int, unit: str) -> int:
    if unit == "MPS":
        return round(speed * 1.943844)
    if unit == "KMH":
        return round(speed * 0.539957)
    return speed


def _add_month(dt: datetime) -> datetime:
    if dt.month == 12:
        return dt.replace(year=dt.year + 1, month=1)
    return dt.replace(month=dt.month + 1)


def _subtract_month(dt: datetime) -> datetime:
    if dt.month == 1:
        return dt.replace(year=dt.year - 1, month=12)
    return dt.replace(month=dt.month - 1)


def infer_observation_time(token: str, reference_time: datetime | None) -> datetime | None:
    """Infer month/year for a DDHHMMZ METAR timestamp nearest to reference_time."""
    match = _TIME_RE.fullmatch(token)
    if not match or reference_time is None:
        return None
    if reference_time.tzinfo is None:
        reference_time = reference_time.replace(tzinfo=timezone.utc)
    day, hour, minute = (int(part) for part in match.groups())
    try:
        candidate = datetime(
            reference_time.year,
            reference_time.month,
            day,
            hour,
            minute,
            tzinfo=timezone.utc,
        )
    except ValueError:
        return None

    # METAR day-of-month is ambiguous. Choose the monthly occurrence closest to
    # the observation/reference instant, which handles month boundaries correctly
    # for operational and replay use.
    while candidate - reference_time > timedelta(hours=12):
        candidate = _subtract_month(candidate)
    while reference_time - candidate > timedelta(days=15):
        candidate = _add_month(candidate)
    return candidate


def _parse_rvr_reading(token: str) -> RvrReading | None:
    match = _RVR_RE.fullmatch(token)
    if not match:
        return None
    runway = "R" + match.group("runway")
    if match.group("missing"):
        return RvrReading(runway=runway, meters=None, missing=True)

    low_modifier = match.group("lowmod")
    low = int(match.group("low"))
    high = int(match.group("high")) if match.group("high") else None

    if match.group("feet"):
        low = round(low * FT_TO_M)
        high = round(high * FT_TO_M) if high is not None else None

    # For a variable range, use the low end for worst-case operational planning.
    # M means strictly below the reportable value; represent it one metre lower
    # so threshold logic does not treat M0050 as if it were exactly 50m. P means
    # above the top measurable value, so the printed value remains conservative.
    meters = max(0, low - 1) if low_modifier == "M" else low
    return RvrReading(
        runway=runway,
        meters=meters,
        modifier=low_modifier,
        variable_high_m=high,
        trend=match.group("trend"),
    )


def _is_weather_token(token: str) -> bool:
    core = token.lstrip("+-")
    if not core or len(core) % 2:
        return False
    pairs = [core[index:index + 2] for index in range(0, len(core), 2)]
    if not pairs:
        return False
    start = 0
    if pairs[0] in _WX_DESCRIPTORS:
        start = 1
    phenomena = pairs[start:]
    return bool(phenomena) and all(pair in _WX_PHENOMENA for pair in phenomena)


def _parse_visibility(tokens: list[str], start: int) -> tuple[int | None, int, bool]:
    if start >= len(tokens):
        return None, start, False
    token = tokens[start]
    if token == "CAVOK":
        return CAVOK_VISIBILITY_M, start + 1, True

    match = re.fullmatch(r"(\d{4})(?:NDV)?", token)
    if match:
        return int(match.group(1)), start + 1, False

    # US/international mixed reports can encode visibility as statute miles.
    whole_match = _US_VIS_RE.fullmatch(token)
    if whole_match:
        miles = int(whole_match.group(2))
        if whole_match.group(1) == "M":
            # M10SM is unusual operationally, but retain a conservative value.
            miles = max(0, miles - 1)
        return round(miles * STATUTE_MILE_M), start + 1, False

    frac_match = _US_VIS_FRAC_RE.fullmatch(token)
    if frac_match:
        numerator = int(frac_match.group(2))
        denominator = int(frac_match.group(3))
        return round((numerator / denominator) * STATUTE_MILE_M), start + 1, False

    # A whole-mile token followed by a fraction token, e.g. "1 1/2SM".
    if re.fullmatch(r"\d+", token) and start + 1 < len(tokens):
        frac_match = _US_VIS_FRAC_RE.fullmatch(tokens[start + 1])
        if frac_match:
            numerator = int(frac_match.group(2))
            denominator = int(frac_match.group(3))
            miles = int(token) + numerator / denominator
            return round(miles * STATUTE_MILE_M), start + 2, False

    return None, start, False


def parse_metar(raw_metar: str, reference_time: datetime | None = None, source: str = "LIVE_NOAA") -> MetarObservation:
    """Parse the operational subset of a raw METAR/SPECI string.

    The parser deliberately separates measured runway RVR from prevailing
    visibility. `operational_visibility_m` is the conservative worst measured
    value used by the deterministic queue model, with provenance in
    `operational_visibility_source`.
    """
    normalized = " ".join(raw_metar.upper().split())
    # Some archival feeds preserve spacing artifacts around temperature/QNH
    # groups (for example `15 /14 Q10 17`). Repair those token pairs only for
    # parsing; `raw_metar` remains the normalized original text.
    parse_text = re.sub(r"\b(M?\d{1,2})\s+/(M?\d{1,2}|//)\b", r"\1/\2", normalized)

    def merge_split_qnh(match: re.Match[str]) -> str:
        digits = match.group(1) + match.group(2)
        return f"Q{digits}" if len(digits) == 4 else match.group(0)

    parse_text = re.sub(r"\bQ(\d{2,3})\s+(\d{1,2})\b", merge_split_qnh, parse_text)
    tokens = parse_text.split()
    index = 0
    while index < len(tokens) and _REPORT_TYPE_RE.fullmatch(tokens[index]):
        index += 1

    icao = ""
    if index < len(tokens) and _ICAO_RE.fullmatch(tokens[index]):
        icao = tokens[index]
        index += 1

    observed_at = None
    if index < len(tokens) and _TIME_RE.fullmatch(tokens[index]):
        observed_at = infer_observation_time(tokens[index], reference_time)
        index += 1

    wind_direction = wind_speed = wind_gust = None
    if index < len(tokens):
        wind_match = _WIND_RE.fullmatch(tokens[index])
        if wind_match:
            if wind_match.group(1):
                wind_direction = int(wind_match.group(1))
            wind_speed = _wind_kt(int(wind_match.group(3)), wind_match.group(5))
            if wind_match.group(4):
                wind_gust = _wind_kt(int(wind_match.group(4)), wind_match.group(5))
            index += 1

    # Skip variable wind direction groups such as 180V240.
    if index < len(tokens) and re.fullmatch(r"\d{3}V\d{3}", tokens[index]):
        index += 1

    visibility_m, index, cavok = _parse_visibility(tokens, index)

    rvr_readings: list[RvrReading] = []
    while index < len(tokens):
        reading = _parse_rvr_reading(tokens[index])
        if reading is None:
            break
        rvr_readings.append(reading)
        index += 1

    weather_codes: list[str] = []
    while index < len(tokens) and _is_weather_token(tokens[index]):
        weather_codes.append(tokens[index])
        index += 1

    ceiling_m = None
    temp_c = dewpoint_c = dewpoint_depression = qnh_hpa = None
    for token in tokens[index:]:
        cloud_match = _CLOUD_RE.fullmatch(token)
        if cloud_match and cloud_match.group(2) != "///":
            cloud_base_m = round(int(cloud_match.group(2)) * 100 * FT_TO_M)
            if cloud_match.group(1) in {"BKN", "OVC", "VV"}:
                ceiling_m = cloud_base_m if ceiling_m is None else min(ceiling_m, cloud_base_m)
            continue

        temp_match = _TEMP_RE.fullmatch(token)
        if temp_match and temp_c is None:
            temp_c = _parse_signed_temp(temp_match.group(1))
            if temp_match.group(2) != "//":
                dewpoint_c = _parse_signed_temp(temp_match.group(2))
                dewpoint_depression = round(temp_c - dewpoint_c, 1)
            continue

        qnh_match = _QNH_HPA_RE.fullmatch(token)
        if qnh_match:
            qnh_hpa = float(qnh_match.group(1))
            continue
        altimeter_match = _QNH_INHG_RE.fullmatch(token)
        if altimeter_match:
            qnh_hpa = round(int(altimeter_match.group(1)) * 33.8639 / 100, 1)

    valid_rvr = [reading.meters for reading in rvr_readings if reading.meters is not None]
    min_rvr = min(valid_rvr) if valid_rvr else None
    if min_rvr is not None:
        operational_visibility = min_rvr
        operational_source = "MEASURED_RVR"
    elif visibility_m is not None:
        operational_visibility = visibility_m
        operational_source = "PREVAILING_VISIBILITY_PROXY"
    else:
        operational_visibility = None
        operational_source = "MISSING_UNKNOWN"

    return MetarObservation(
        icao=icao,
        raw_metar=normalized,
        observed_at=observed_at,
        visibility_m=visibility_m,
        rvr_readings=tuple(rvr_readings),
        min_rvr_m=min_rvr,
        operational_visibility_m=operational_visibility,
        operational_visibility_source=operational_source,
        weather_codes=tuple(weather_codes),
        wind_direction_deg=wind_direction,
        wind_speed_kt=wind_speed,
        wind_gust_kt=wind_gust,
        temp_c=temp_c,
        dewpoint_c=dewpoint_c,
        dewpoint_depression_c=dewpoint_depression,
        ceiling_m=ceiling_m,
        qnh_hpa=qnh_hpa,
        cavok=cavok,
        source=source,
    )


def parse_rvr_meters(raw_metar: str) -> int | None:
    """Extract minimum parseable Runway Visual Range (in meters) from raw METAR text."""
    values: list[int] = []
    for token in raw_metar.upper().split():
        reading = _parse_rvr_reading(token)
        if reading is not None and reading.meters is not None:
            values.append(reading.meters)
    if values:
        return min(values)
    matches = [int(m) for m in _RVR_VALUE_RE.findall(raw_metar.upper())]
    return min(matches) if matches else None


def is_lvp_active(rvr_m: int) -> bool:
    """Return True when visibility/RVR drops below the modelled LVP threshold."""
    return rvr_m < LVP_RVR_THRESHOLD_M


def parse_metar_snapshot(
    icao: str,
    raw_metar: str,
    source: str = "LIVE_NOAA",
    reference_time: datetime | None = None,
) -> AirportSnapshot:
    """Parse raw METAR into the backwards-compatible snapshot contract.

    `rvr_m` remains numeric for existing API/UI consumers. When no RVR group is
    reported it is a clearly-labelled prevailing-visibility proxy rather than a
    fabricated RVR measurement.
    """
    obs = parse_metar(raw_metar, reference_time=reference_time, source=source)
    operational = obs.operational_visibility_m
    numeric_operational = operational if operational is not None else CAVOK_VISIBILITY_M
    return AirportSnapshot(
        icao=(obs.icao or icao).upper(),
        raw_metar=obs.raw_metar,
        rvr_m=numeric_operational,
        visibility_m=obs.visibility_m if obs.visibility_m is not None else numeric_operational,
        lvp_active=is_lvp_active(numeric_operational),
        source=source,
        rvr_source=obs.operational_visibility_source,
        operational_visibility_m=operational,
        weather_codes=obs.weather_codes,
        temp_c=obs.temp_c,
        dewpoint_c=obs.dewpoint_c,
        dewpoint_depression_c=obs.dewpoint_depression_c,
        wind_speed_kt=obs.wind_speed_kt,
        observed_at=obs.observed_at,
    )

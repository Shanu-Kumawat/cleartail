from datetime import datetime, timezone

from cleartail_engine.metar import parse_metar, parse_metar_snapshot, parse_rvr_meters


def test_parse_vidp_multiple_runway_rvr_and_missing_values() -> None:
    raw = "METAR VIDP 150200Z 24003KT 0050 R28/0100 R27///// R29R/0075 R29L/0100 FG VV/// 12/11 Q1018 NOSIG"

    obs = parse_metar(raw)

    assert obs.icao == "VIDP"
    assert obs.visibility_m == 50
    assert obs.min_rvr_m == 75
    assert obs.operational_visibility_m == 75
    assert obs.operational_visibility_source == "MEASURED_RVR"
    assert "FG" in obs.weather_codes
    assert obs.temp_c == 12
    assert obs.dewpoint_c == 11
    assert obs.dewpoint_depression_c == 1
    assert obs.qnh_hpa == 1018


def test_parse_vilk_midpoint_and_variable_rvr_conservatively() -> None:
    raw = "METAR VILK 180130Z 31004KT 0100 R27/0350 R27M/0350 R09/0275 FG VV/// 08/08 Q1017 NOSIG"

    obs = parse_metar(raw)

    assert obs.min_rvr_m == 275
    assert obs.operational_visibility_m == 275
    assert {reading.runway for reading in obs.rvr_readings} == {"R27", "R27M", "R09"}


def test_rvr_prefixes_and_variable_range_use_conservative_values() -> None:
    raw = "VIDP 180000Z 00000KT 0200 R28/P2000 R27/M0050 R29R/0100V0300D FG 10/10 Q1018"

    obs = parse_metar(raw)
    readings = {reading.runway: reading for reading in obs.rvr_readings}

    assert readings["R28"].meters == 2000
    assert readings["R28"].modifier == "P"
    assert readings["R27"].meters == 49
    assert readings["R27"].modifier == "M"
    assert readings["R29R"].meters == 100
    assert readings["R29R"].variable_high_m == 300
    assert readings["R29R"].trend == "D"
    assert parse_rvr_meters(raw) == 49


def test_parse_clear_metar_uses_visibility_proxy_without_pretending_it_is_rvr() -> None:
    raw = "METAR VOBL 180600Z 12008KT 6000 FEW012 24/12 Q1020 NOSIG"

    obs = parse_metar(raw)
    snap = parse_metar_snapshot("VOBL", raw)

    assert obs.min_rvr_m is None
    assert obs.visibility_m == 6000
    assert obs.operational_visibility_m == 6000
    assert obs.operational_visibility_source == "PREVAILING_VISIBILITY_PROXY"
    assert snap.rvr_m == 6000  # backwards-compatible numeric field
    assert snap.visibility_m == 6000
    assert snap.rvr_source == "PREVAILING_VISIBILITY_PROXY"


def test_parse_cavok_negative_temperatures_and_ceiling() -> None:
    raw = "METAR VIAR 010600Z 00000KT CAVOK M02/M05 Q1024 NOSIG"

    obs = parse_metar(raw)

    assert obs.cavok is True
    assert obs.visibility_m == 9999
    assert obs.temp_c == -2
    assert obs.dewpoint_c == -5
    assert obs.dewpoint_depression_c == 3


def test_parse_vertical_visibility_ceiling_in_meters() -> None:
    raw = "VIDP 180030Z 00000KT 0125 R28/0125N FG VV001 07/07 Q1018 NOSIG"

    obs = parse_metar(raw)

    assert obs.ceiling_m == 30


def test_parse_us_statute_mile_visibility_to_meters() -> None:
    raw = "METAR KJFK 180600Z 18005KT 1 1/2SM BR FEW010 02/01 A2992"

    obs = parse_metar(raw)

    assert obs.visibility_m == 2414


def test_infer_observation_time_from_report_day_and_reference_time() -> None:
    raw = "VIDP 182200Z 26004KT 0050 R28/0125 FG VV/// 11/11 Q1017 NOSIG"
    reference = datetime(2025, 12, 19, 2, 0, tzinfo=timezone.utc)

    obs = parse_metar(raw, reference_time=reference)

    assert obs.observed_at == datetime(2025, 12, 18, 22, 0, tzinfo=timezone.utc)


def test_m_prefix_rvr_is_modelled_below_the_reporting_threshold() -> None:
    raw = "VIDP 180000Z 00000KT 0200 R27/M0050 FG 10/10 Q1018"

    obs = parse_metar(raw)

    assert obs.rvr_readings[0].modifier == "M"
    assert obs.rvr_readings[0].meters == 49
    assert obs.operational_visibility_m == 49


def test_rvr_reported_in_feet_is_converted_to_meters() -> None:
    raw = "METAR KJFK 180600Z 18005KT 1SM R04R/3000FT BR FEW010 02/01 A2992"

    obs = parse_metar(raw)

    assert obs.rvr_readings[0].meters == 914
    assert obs.operational_visibility_m == 914


def test_parse_archive_spacing_artifacts_in_temperature_and_qnh() -> None:
    raw = "VEPT 250000Z 00000KT 1500 R25/1900 R07/1700 BR FEW020 SCT100 15 /14 Q10 17 NOSIG"

    obs = parse_metar(raw)

    assert obs.temp_c == 15
    assert obs.dewpoint_c == 14
    assert obs.dewpoint_depression_c == 1
    assert obs.qnh_hpa == 1017


def test_parse_inhg_altimeter_and_mps_wind_units() -> None:
    raw = "METAR KJFK 180600Z 18005MPS 10SM FEW010 02/01 A2992"

    obs = parse_metar(raw)

    assert obs.wind_speed_kt == 10
    assert obs.qnh_hpa == 1013.2


def test_parse_combined_weather_descriptors_and_intensity_prefixes() -> None:
    raw = "VIDP 180600Z 12008KT 3000 +TSRA -FZDZ MIFG FEW010 12/10 Q1018"

    obs = parse_metar(raw)

    assert obs.weather_codes == ("+TSRA", "-FZDZ", "MIFG")


def test_missing_visibility_is_explicitly_unknown_not_zero_or_rvr() -> None:
    raw = "VIDP 180600Z 12008KT BR FEW010 12/10 Q1018"

    obs = parse_metar(raw)

    assert obs.visibility_m is None
    assert obs.min_rvr_m is None
    assert obs.operational_visibility_m is None
    assert obs.operational_visibility_source == "MISSING_UNKNOWN"


def test_parse_archive_three_plus_one_qnh_spacing_artifact() -> None:
    raw = "VEPT 190000Z 27006KT 0300 R25/1700 R07/1700 FG VV/// 13/12 Q101 6 BECMG 350 FG"

    obs = parse_metar(raw)

    assert obs.qnh_hpa == 1016

from datetime import datetime, timezone

from cleartail_engine.noaa import (
    merge_observed_and_forecast,
    weather_point_from_noaa_metar,
    weather_points_from_noaa_metars,
    weather_points_from_noaa_taf,
)

UTC = timezone.utc


def metar_record(obs_time: int = 1797575400) -> dict:
    return {
        "icaoId": "VIDP",
        "obsTime": obs_time,
        "rawOb": "METAR VIDP 180630Z 28010KT 2500 HZ NSC 18/05 Q1018 NOSIG",
        "lat": 28.567,
        "lon": 77.117,
    }


def test_noaa_metar_uses_raw_metric_visibility_not_statute_mile_json_field() -> None:
    record = metar_record()
    record["visib"] = 1.55  # NOAA JSON unit: statute miles; rawOb says 2500 meters.

    point = weather_point_from_noaa_metar(record)

    assert point.time_utc == datetime(2026, 12, 18, 6, 30, tzinfo=UTC)
    assert point.visibility_m == 2500
    assert point.operational_visibility_m == 2500
    assert point.visibility_source == "PREVAILING_VISIBILITY_PROXY"
    assert point.temp_c == 18
    assert point.dewpoint_c == 5
    assert point.source == "LIVE_NOAA"


def test_noaa_metars_group_sorted_history_by_airport() -> None:
    older = metar_record(1797571800)
    newer = metar_record(1797575400)
    other = dict(metar_record(1797575400))
    other["icaoId"] = "VILK"
    other["rawOb"] = "VILK 180630Z 27004KT 0800 R27/P2000 BR 13/12 Q1019"

    grouped = weather_points_from_noaa_metars([newer, other, older])

    assert list(grouped) == ["VIDP", "VILK"]
    assert [point.time_utc.minute for point in grouped["VIDP"]] == [30, 30]
    assert [point.time_utc.hour for point in grouped["VIDP"]] == [5, 6]
    assert grouped["VILK"][0].rvr_m == 2000


def test_noaa_taf_forecast_converts_statute_mile_visibility_to_meters() -> None:
    taf = {
        "icaoId": "VIDP",
        "fcsts": [
            {"timeFrom": 1797573600, "timeBec": None, "visib": 1.24, "wxString": "HZ", "wspd": 8},
            {"timeFrom": 1797638400, "timeBec": 1797645600, "visib": 0.5, "wxString": "MIFG", "wspd": 4},
        ],
    }

    points = weather_points_from_noaa_taf(taf)

    assert len(points) == 2
    assert points[0].operational_visibility_m == 1996
    assert points[1].time_utc == datetime.fromtimestamp(1797645600, UTC)
    assert points[1].operational_visibility_m == 805
    assert points[1].weather_codes == ("MIFG",)
    assert points[1].forecast is True
    assert points[1].source == "LIVE_NOAA_TAF"


def test_merge_observed_and_forecast_discards_stale_forecast_overlap() -> None:
    observed = weather_points_from_noaa_metars([metar_record()])["VIDP"]
    forecast = weather_points_from_noaa_taf(
        {
            "icaoId": "VIDP",
            "fcsts": [
                {"timeFrom": 1797570000, "timeBec": None, "visib": 0.5, "wxString": "FG"},
                {"timeFrom": 1797580000, "timeBec": None, "visib": 2.0, "wxString": "HZ"},
            ],
        }
    )

    merged = merge_observed_and_forecast(observed, forecast)

    assert len(merged) == 2
    assert merged[0].source == "LIVE_NOAA"
    assert merged[1].source == "LIVE_NOAA_TAF"
    assert merged[1].operational_visibility_m == 3219


def test_noaa_epoch_zero_observation_time_is_not_discarded_as_falsey() -> None:
    point = weather_point_from_noaa_metar({
        "icaoId": "VIDP",
        "obsTime": 0,
        "rawOb": "VIDP 010000Z 00000KT 1200 BR 10/08 Q1018",
    })

    assert point.time_utc.timestamp() == 0
    assert point.operational_visibility_m == 1200


def test_noaa_taf_accepts_plus_suffixed_statute_mile_visibility() -> None:
    points = weather_points_from_noaa_taf({
        "icaoId": "VIDP",
        "fcsts": [{"timeFrom": 1_700_000_000, "visib": "6+", "wxString": "HZ", "wspd": 8}],
    })

    assert len(points) == 1
    assert points[0].operational_visibility_m == 9656

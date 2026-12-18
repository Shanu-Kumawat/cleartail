from datetime import datetime, timezone

from cleartail_engine.replay import (
    airport_timeline_from_fixture,
    rotation_specs_from_fixture,
    simulate_replay_flight,
)


def tiny_fixture() -> dict:
    return {
        "replay_id": "unit_replay",
        "service_date_ist": "2025-12-19",
        "airports": {
            "VIDP": {
                "timeline": [
                    {
                        "time_utc": "2025-12-18T22:00:00Z",
                        "raw_metar": "VIDP 182200Z 00000KT 0050 R28/0100 FG 11/11 Q1018",
                        "operational_visibility_m": 100,
                        "visibility_source": "MEASURED_RVR",
                        "rvr_m": 100,
                        "visibility_m": 50,
                        "weather_codes": ["FG"],
                        "temp_c": 11,
                        "dewpoint_c": 11,
                    },
                    {
                        "time_utc": "2025-12-19T06:00:00Z",
                        "raw_metar": "VIDP 190600Z 00000KT 1000 BR 14/12 Q1018",
                        "operational_visibility_m": 1000,
                        "visibility_source": "PREVAILING_VISIBILITY_PROXY",
                        "rvr_m": None,
                        "visibility_m": 1000,
                        "weather_codes": ["BR"],
                    },
                ]
            },
            "VOHS": {
                "timeline": [
                    {
                        "time_utc": "2025-12-18T22:00:00Z",
                        "raw_metar": "VOHS 182200Z 09006KT 5000 NSC 22/14 Q1016",
                        "operational_visibility_m": 5000,
                        "visibility_source": "PREVAILING_VISIBILITY_PROXY",
                        "visibility_m": 5000,
                    }
                ]
            },
        },
        "rotations": {
            "6E-214": {
                "flight": "6E-214",
                "tail_reg": "VT-IJB",
                "hops": [
                    {"airport": "VIDP", "scheduled_ist": "06:00", "turnaround_slack_min": 0},
                    {"airport": "VOHS", "scheduled_ist": "08:40", "turnaround_slack_min": 20},
                ],
            }
        },
    }


def test_airport_timeline_preserves_archive_provenance_and_observation_fields() -> None:
    timeline = airport_timeline_from_fixture(tiny_fixture()["airports"]["VIDP"], source="REPLAY_ARCHIVE")

    assert len(timeline) == 2
    first = timeline[0]
    assert first.time_utc == datetime(2025, 12, 18, 22, 0, tzinfo=timezone.utc)
    assert first.operational_visibility_m == 100
    assert first.rvr_m == 100
    assert first.visibility_m == 50
    assert first.weather_codes == ("FG",)
    assert first.source == "REPLAY_ARCHIVE"


def test_rotation_specs_parse_fixture_hops() -> None:
    rotations = rotation_specs_from_fixture(tiny_fixture())

    spec = rotations["6E-214"]
    assert spec.tail_reg == "VT-IJB"
    assert spec.hops[0].airport == "VIDP"
    assert spec.hops[1].turnaround_slack_min == 20


def test_simulate_replay_flight_uses_service_date_and_archive_timelines() -> None:
    result = simulate_replay_flight(tiny_fixture(), "6E-214")

    assert result.flight == "6E-214"
    assert result.hops[0].operational_visibility_m == 100
    assert result.hops[0].runway_wait_min > 0
    assert result.assessment_source == "TIME_AWARE_QUEUE_MODEL"


def test_unknown_replay_flight_raises_key_error_with_flight_number() -> None:
    try:
        simulate_replay_flight(tiny_fixture(), "UNKNOWN-1")
    except KeyError as exc:
        assert "UNKNOWN-1" in str(exc)
    else:
        raise AssertionError("expected KeyError")

"""Cedar Policy Test Suite Scaffold.

Owner: Person 3 (Strands Agent, Cedar & Polly Voice)
TODO (Person 3): Wire cedarpy (`uv add cedarpy`) and assert live ALLOW/DENY decisions
against `policies/cleartail.cedar` for all 6 policies.
"""

from pathlib import Path

POLICY_FILE = Path(__file__).resolve().parents[1] / "cleartail.cedar"


def test_all_six_forbid_policies_present() -> None:
    text = POLICY_FILE.read_text(encoding="utf-8")
    assert text.count("forbid (") == 6
    assert "upstream_min_rvr_m < 550" in text
    assert "family_alert_consent == false" in text
    assert "metar_age_min > 90" in text

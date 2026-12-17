from cleartail_engine.cascade import propagate_tail_cascade
from cleartail_engine.metar import is_lvp_active, parse_metar_snapshot, parse_rvr_meters


def test_parse_vidp_cat3_rvr() -> None:
    raw = "VIDP 180030Z 00000KT 0125 R28/0125N FG VV001 07/07 Q1018 NOSIG"
    assert parse_rvr_meters(raw) == 125
    assert is_lvp_active(125) is True


def test_three_hop_cascade_propagates_delhi_fog_to_sunny_blr() -> None:
    snaps = {
        "VIDP": parse_metar_snapshot("VIDP", "VIDP 180030Z 00000KT 0125 R28/0125N FG 07/07"),
        "VOHS": parse_metar_snapshot("VOHS", "VOHS 180030Z 09006KT 6000 NSC 22/14"),
        "VOBL": parse_metar_snapshot("VOBL", "VOBL 180030Z 08005KT 9999 FEW025 24/13"),
    }
    res = propagate_tail_cascade(
        flight="6E-214",
        tail_reg="VT-IJB",
        hop_airports=[("VIDP", "06:00", 0), ("VOHS", "08:40", 20), ("VOBL", "11:00", 0)],
        snapshots=snaps,
    )
    assert res.projected_delay_min == 135
    assert res.recommendation == "HOLD_AT_HOME"
    assert res.hops[0].lvp_active is True
    assert res.hops[2].lvp_active is False

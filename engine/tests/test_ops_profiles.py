from cleartail_engine.ops_profiles import DEFAULT_AIRPORT_OPS, airport_ops_profile

TRACKED_AIRPORTS = ("VIDP", "VILK", "VIAR", "VIJP", "VEPT", "VOBL", "VABB", "VOHS", "VOGO", "VOMM", "VECC")


def test_default_ops_profiles_cover_all_tracked_airports() -> None:
    assert tuple(DEFAULT_AIRPORT_OPS) == TRACKED_AIRPORTS
    for icao in TRACKED_AIRPORTS:
        profile = DEFAULT_AIRPORT_OPS[icao]
        assert profile.icao == icao
        assert profile.normal_departure_capacity_per_hr > 0
        assert 0 < profile.peak_departure_demand_per_hr < profile.normal_departure_capacity_per_hr


def test_unknown_airport_uses_conservative_generic_profile_with_icao() -> None:
    profile = airport_ops_profile("VOTEST")

    assert profile.icao == "VOTEST"
    assert profile.normal_departure_capacity_per_hr <= 12


def test_vidp_peak_departure_bank_is_close_to_normal_capacity() -> None:
    profile = DEFAULT_AIRPORT_OPS["VIDP"]

    assert profile.normal_departure_capacity_per_hr == 40.0
    assert profile.peak_departure_demand_per_hr == 32.0

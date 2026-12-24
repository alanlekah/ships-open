from app.geo import land_index


def test_coast_detail_has_the_islands_50m_misses():
    land = land_index()
    assert land.dist_nm(25.7661, -80.13901) < 1.0  # Government Cut, off South Beach
    assert land.dist_nm(25.7500, -79.2837) < 1.0  # Bimini pier: no Bimini in 50m
    assert not land.is_land(18.4150, -64.6120)  # Road Town harbour: 50m fills it


def test_calibrated_harbors_stay_on_50m():
    land = land_index()
    assert round(land.dist_nm(42.4135, -70.7169), 2) == 9.53  # Boston opening
    assert round(land.dist_nm(28.3319, -80.4720), 2) == 5.85  # Canaveral opening

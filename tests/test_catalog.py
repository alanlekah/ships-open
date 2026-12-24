from app.catalog import AIS_MMSI_LIMIT, all_mmsis, search_ships, ship_by_mmsi

MSC_FLEET = {
    "MSC Armonia",
    "MSC Sinfonia",
    "MSC Lirica",
    "MSC Opera",
    "MSC Musica",
    "MSC Orchestra",
    "MSC Poesia",
    "MSC Magnifica",
    "MSC Fantasia",
    "MSC Splendida",
    "MSC Divina",
    "MSC Preziosa",
    "MSC Meraviglia",
    "MSC Bellissima",
    "MSC Grandiosa",
    "MSC Virtuosa",
    "MSC Euribia",
    "MSC Seaside",
    "MSC Seaview",
    "MSC Seashore",
    "MSC Seascape",
    "MSC World Europa",
    "MSC World America",
}


def test_catalog_fits_aisstream_mmsi_limit():
    mmsis = all_mmsis()
    assert 4 <= len(mmsis) <= AIS_MMSI_LIMIT
    assert len(mmsis) == len(set(mmsis))
    assert "311000983" in mmsis
    assert "311000807" in mmsis
    assert "249193000" in mmsis


def test_virgin_and_celebrity_are_searchable():
    names = {s["name"] for s in search_ships("lady")}
    assert "Scarlet Lady" in names
    assert "Valiant Lady" in names
    assert "Resilient Lady" in names
    assert "Brilliant Lady" in names
    celeb = search_ships("celebrity")
    assert any(s["name"] == "Celebrity Beyond" and s["mmsi"] == "215808000" for s in celeb)
    assert ship_by_mmsi("311000807")["name"] == "Scarlet Lady"


def test_empty_search_leads_with_virgin():
    rows = search_ships("")
    assert rows[0]["line"] == "Virgin Voyages"


def test_msc_fleet_is_searchable():
    rows = search_ships("msc")
    names = {s["name"] for s in rows}
    assert names == MSC_FLEET
    america = next(s for s in rows if s["name"] == "MSC World America")
    assert america["mmsi"] == "249193000"
    assert america["imo"] == "9837432"
    assert america["line"] == "MSC"
    assert ship_by_mmsi("249193000")["name"] == "MSC World America"
    typed = search_ships("world america")
    assert any(s["name"] == "MSC World America" for s in typed)

from app.ports import find_port, nearest_port


def test_itinerary_names_resolve_without_a_hand_drawn_fairway():
    assert find_port("Saint John") is not None
    assert find_port("Saint John").id == "saint_john"
    assert find_port("CASJB").id == "saint_john"
    assert find_port("Halifax, Canada").id == "halifax"
    assert find_port("Portland, Maine").id == "portland_maine"
    assert find_port("CAHAL").id == "halifax"


def test_st_johns_antigua_is_not_saint_john_nb():
    port = find_port("St. Johns, Antigua")
    assert port is not None
    assert port.id == "antigua"


def test_nearest_port_finds_boston_berth():
    port = nearest_port(42.3435, -71.0342, max_nm=5)
    assert port is not None
    assert port.id == "boston"

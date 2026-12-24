from app.port_routes import route_from_text
from app.worker import _next_tag


def test_new_york_destination_picks_a_nyc_fairway():
    rid = route_from_text("New York, United States", 40.77, -74.00)
    assert rid == "manhattan"
    rid = route_from_text("USNYC")
    assert rid in {"manhattan", "brooklyn", "cape_liberty"}
    assert route_from_text("Cape Liberty") == "cape_liberty"
    assert route_from_text("Miami") == "miami"


def test_week_long_watch_fires_on_next_sailaway():
    from shapely.geometry import Polygon

    from app.geo import LandIndex
    from app.predict import predict

    land = LandIndex.from_polygons([
        Polygon([(-80.0, 25.0), (-82.40, 25.0), (-82.40, 29.5), (-80.0, 29.5), (-80.0, 25.0)])
    ])
    at_sea = predict("311000983", land, 25.5, -79.5, sog=16.0)
    assert _next_tag(None, at_sea) == "outside"
    assert _next_tag("outside", at_sea) is None
    docked = predict("311001178", land, 27.9420, -82.4460, sog=0.0, prefer_route_id="tampa")
    assert _next_tag("outside", docked) == "waiting"
    moving = predict("311001178", land, 27.9420, -82.4460, sog=8.0, prefer_route_id="tampa")
    assert _next_tag("waiting", moving) == "moving"
    assert _next_tag("outside", moving) is None


def _nyc_land():
    from shapely.geometry import Polygon

    from app.geo import LandIndex

    return LandIndex.from_polygons([
        Polygon([(-74.30, 40.45), (-74.08, 40.45), (-74.08, 40.90), (-74.30, 40.90), (-74.30, 40.45)]),
        Polygon([(-73.98, 40.55), (-73.70, 40.55), (-73.70, 40.90), (-73.98, 40.90), (-73.98, 40.55)]),
    ])


def test_inbound_new_york_does_not_ntfy_sailaway():
    from app.predict import predict

    land = _nyc_land()
    inbound = predict(
        "311000983",
        land,
        40.5900,
        -74.0450,
        sog=12.0,
        cog=10.0,
        destination="New York",
        prefer_route_id="brooklyn",
    )
    assert inbound.status == "arriving"
    assert inbound.inbound is True
    assert inbound.eta_min is None
    assert inbound.eligible is True
    assert _next_tag(None, inbound) == "arriving"
    assert _next_tag("waiting", inbound) == "arriving"
    assert _next_tag("moving", inbound) == "arriving"
    assert _next_tag("arriving", inbound) is None


def test_inbound_dest_without_cog_still_arriving():
    from app.predict import predict

    land = _nyc_land()
    inbound = predict(
        "311000983",
        land,
        40.5900,
        -74.0450,
        sog=12.0,
        destination="en route to the port of New York",
        prefer_route_id="brooklyn",
    )
    assert inbound.status == "arriving"
    assert _next_tag("waiting", inbound) == "arriving"


def _boston_land():
    from shapely.geometry import Polygon

    from app.geo import LandIndex

    return LandIndex.from_polygons([
        Polygon([(-71.12, 42.28), (-71.04, 42.28), (-71.04, 42.40), (-71.12, 42.40), (-71.12, 42.28)]),
    ])


def test_next_port_destination_is_not_this_arrival():
    from app.predict import predict

    land = _boston_land()
    leaving = predict(
        "311000983",
        land,
        42.3438,
        -71.0141,
        sog=1.3,
        cog=55.0,
        destination="New York, United States",
        nav_status=0,
    )
    assert leaving.status in {"underway_closed", "open_soon"}
    assert leaving.inbound is not True
    assert leaving.route_id == "boston"
    assert _next_tag("arriving", leaving) == "moving"
    assert _next_tag("waiting", leaving) == "moving"


def test_boston_destination_picks_reserved_channel():
    assert route_from_text("Boston, United States") == "boston"
    assert route_from_text("USBOS") == "boston"
    assert route_from_text("Saint John, Canada") == "saint_john"


def test_published_departure_beats_a_bow_pointed_at_the_pier():
    from datetime import datetime, timezone

    from app.geo import land_index
    from app.predict import predict

    # In the cut, heading west toward the pier, but the Miami call sailed at 4:30.
    leaving = predict(
        "249193000",
        land_index(),
        25.7760,
        -80.1680,
        sog=6.0,
        cog=270.0,
        nav_status=0,
        destination="DOPOP",
        now=datetime(2026, 10, 17, 20, 45, tzinfo=timezone.utc),
    )
    assert leaving.inbound is not True
    assert leaving.status in {"underway_closed", "open_soon"}
    assert leaving.route_id == "miami"
    assert _next_tag("arriving", leaving) == "moving"


def test_hours_after_departure_an_approach_is_an_arrival_again():
    from datetime import datetime, timezone

    from app.geo import land_index
    from app.predict import predict

    # Same bow-toward-the-pier fix, but 1:45 AM, well after the 4:30 call.
    inbound = predict(
        "249193000",
        land_index(),
        25.7760,
        -80.1680,
        sog=6.0,
        cog=270.0,
        nav_status=0,
        destination="DOPOP",
        now=datetime(2026, 10, 18, 5, 45, tzinfo=timezone.utc),
    )
    assert inbound.status == "arriving"
    assert inbound.inbound is True


def test_before_published_departure_miami_approach_stays_an_arrival():
    from datetime import datetime, timezone

    from app.geo import land_index
    from app.predict import predict

    inbound = predict(
        "249193000",
        land_index(),
        25.7760,
        -80.1680,
        sog=6.0,
        cog=270.0,
        nav_status=0,
        destination="DOPOP",
        now=datetime(2026, 10, 17, 14, 0, tzinfo=timezone.utc),
    )
    assert inbound.status == "arriving"
    assert inbound.inbound is True


def test_miami_past_the_pin_heading_away_is_a_sailaway():
    from app.geo import land_index
    from app.predict import predict

    # World America, 17 Oct 2026: west of the Miami pin, still making 4 kt.
    leaving = predict(
        "249193000",
        land_index(),
        25.78361,
        -80.18118,
        sog=4.1,
        cog=292.5,
        nav_status=0,
        destination="DOPOP",
    )
    assert leaving.inbound is not True
    assert leaving.status in {"underway_closed", "open_soon"}
    assert leaving.route_id == "miami"
    assert _next_tag("arriving", leaving) == "moving"


def test_nassau_swing_onto_the_pier_is_not_a_sailaway():
    from app.geo import land_index
    from app.predict import predict

    # Wonder of the Seas, 13 Dec 2026: past the old Nassau pin, turning east
    # onto the berth with AIS still bound for Nassau. Both fixes sent false
    # alerts.
    land = land_index()
    for lat, lon, sog, cog in ((25.0838, -77.3440, 3.0, 98.0), (25.0830, -77.3406, 1.0, 104.0)):
        berthing = predict(
            "311001033",
            land,
            lat,
            lon,
            sog=sog,
            cog=cog,
            nav_status=0,
            destination="BSCOC>BSNAS",
        )
        assert _next_tag("arriving", berthing) is None


def test_nassau_sailaway_after_the_stop_still_ntfys():
    from app.geo import land_index
    from app.predict import predict

    # That evening, still within a mile of Nassau but AIS now bound for Miami:
    # a real departure, even right after a "coming in".
    leaving = predict(
        "311001033",
        land_index(),
        25.0890,
        -77.3552,
        sog=8.0,
        cog=330.0,
        nav_status=0,
        destination="BSNAS>USMIA",
    )
    assert leaving.status in {"underway_closed", "open_soon"}
    assert _next_tag("waiting", leaving) == "moving"
    assert _next_tag("arriving", leaving) == "moving"


def test_nassau_pulling_off_the_wharf_westbound_is_a_sailaway():
    from app.geo import land_index
    from app.ports import find_port
    from app.predict import predict

    # Ships leave Prince George Wharf west along the harbor. With the pin
    # 0.6 nm west of the wharf that read as "coming in" until the entrance.
    assert find_port("Nassau").point == (25.0825, -77.3405)
    land = land_index()
    for lat, lon, sog, cog in ((25.0827, -77.3397, 1.5, 285.0), (25.0840, -77.3460, 5.0, 290.0)):
        leaving = predict(
            "311001033",
            land,
            lat,
            lon,
            sog=sog,
            cog=cog,
            nav_status=0,
            destination="BSNAS>USMIA",
        )
        assert leaving.status in {"underway_closed", "open_soon"}
        assert leaving.route_id == "nassau"
        assert _next_tag("waiting", leaving) == "moving"


def test_nassau_approach_from_the_west_entrance_is_an_arrival():
    from app.geo import land_index
    from app.predict import predict

    # Wonder of the Seas, 13 Dec 2026, inbound through the western entrance.
    for lat, lon, sog, cog in ((25.1213, -77.3733, 9.2, 150.0), (25.0890, -77.3552, 9.7, 157.0)):
        coming = predict(
            "311001033",
            land_index(),
            lat,
            lon,
            sog=sog,
            cog=cog,
            nav_status=0,
            destination="BSCOC>BSNAS",
        )
        assert coming.status == "arriving"
        assert _next_tag("outside", coming) == "arriving"


def test_outbound_after_nyc_arrival_still_ntfys():
    from datetime import datetime, timezone

    from app.predict import predict

    land = _nyc_land()
    leaving = predict(
        "311000983",
        land,
        40.6840,
        -74.0150,
        sog=8.0,
        cog=180.0,
        destination="Nassau",
        prefer_route_id="brooklyn",
        now=datetime(2026, 9, 27, 16, 0, tzinfo=timezone.utc),
    )
    assert leaving.status in {"underway_closed", "open_soon"}
    assert leaving.inbound is False
    assert _next_tag("waiting", leaving) == "moving"
    assert _next_tag("arriving", leaving) == "moving"


def test_global_model_replays_observed_boston_opening():
    from datetime import datetime, timezone

    from app.geo import land_index
    from app.predict import predict

    p = predict(
        "311000983",
        land_index(),
        42.37318,
        -70.91011,
        sog=8.2,
        cog=55.3,
        destination="New York, United States",
        now=datetime(2026, 9, 21, 16, 0, tzinfo=timezone.utc),
    )
    assert p.status in {"underway_closed", "open_soon"}
    assert p.eta_min is not None and 40 < p.eta_min < 55
    assert p.remaining_nm is not None and p.remaining_nm > 8
    assert p.next_port == "Portland, Maine"


def test_inbound_halifax_is_not_a_new_sailaway():
    from datetime import datetime, timezone

    from app.geo import land_index
    from app.predict import predict
    from app.worker import _next_tag

    land = land_index()
    morning = datetime(2026, 9, 25, 9, 30, tzinfo=timezone.utc)
    offshore = predict(
        "311000983",
        land,
        44.42,
        -64.00,
        sog=16.0,
        cog=55.0,
        destination="Halifax",
        now=morning,
    )
    assert offshore.inbound is True
    assert offshore.status in {"open", "arriving"}
    assert offshore.status != "underway_closed"
    assert offshore.next_port == "Halifax"

    inbound = predict(
        "311000983",
        land,
        44.55,
        -63.72,
        sog=12.0,
        cog=40.0,
        destination="Halifax",
        now=morning,
    )
    assert inbound.inbound is True
    assert inbound.status == "arriving"
    assert inbound.eta_min is None
    now = 1_000_000.0
    assert _next_tag("open", inbound, last_eta=0.0, last_at=now - 4 * 3600, now=now) == "arriving"
    assert _next_tag("outside", inbound, last_eta=0.0, last_at=now - 4 * 3600, now=now) == "arriving"


def test_late_halifax_arrival_after_scheduled_time_is_still_arriving():
    from datetime import datetime, timezone

    from app.geo import land_index
    from app.predict import predict
    from app.worker import _next_tag

    inbound = predict(
        "311000983",
        land_index(),
        44.55,
        -63.72,
        sog=12.0,
        cog=40.0,
        destination="Halifax",
        now=datetime(2026, 9, 25, 12, 30, tzinfo=timezone.utc),
    )
    assert inbound.inbound is True
    assert inbound.status == "arriving"
    now = 1_000_000.0
    assert _next_tag("open", inbound, last_eta=0.0, last_at=now - 4 * 3600, now=now) == "arriving"


def test_docked_halifax_waiting_becomes_moving_on_sailaway():
    from datetime import datetime, timezone

    from app.calibration import opening_model
    from app.geo import land_index
    from app.predict import predict
    from app.worker import _next_tag

    assert opening_model("halifax").threshold_nm == 3.0
    land = land_index()
    evening = datetime(2026, 9, 25, 21, 0, tzinfo=timezone.utc)
    docked = predict(
        "311000983",
        land,
        44.6355,
        -63.5487,
        sog=0.1,
        cog=233.8,
        destination="New York",
        nav_status=1,
        now=evening,
    )
    assert docked.status == "waiting_to_sail"
    assert docked.inbound is not True
    assert docked.route_id == "halifax"

    leaving = predict(
        "311000983",
        land,
        44.6355,
        -63.5487,
        sog=1.0,
        cog=219.2,
        destination="New York",
        nav_status=1,
        now=evening,
    )
    assert leaving.status in {"underway_closed", "open_soon"}
    assert leaving.inbound is not True
    assert _next_tag("waiting", leaving) == "moving"

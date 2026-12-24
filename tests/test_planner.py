from shapely.geometry import Polygon

from app.geo import LandIndex, path_nm
from app.planner import plan_path
from app.port_routes import route_by_id


def fake_gulf() -> LandIndex:
    # Peninsula east of Tampa Bay: ships must run south then west.
    return LandIndex.from_polygons([
        Polygon([
            (-80.0, 25.0),
            (-82.40, 25.0),
            (-82.40, 29.5),
            (-80.0, 29.5),
            (-80.0, 25.0),
        ])
    ])


def test_tampa_path_follows_the_bay():
    land = fake_gulf()
    route = route_by_id("tampa")
    start = route.coords[0]
    planned = plan_path(start[0], start[1], land, prefer_route_id="tampa")
    assert planned.route_id == "tampa"
    assert planned.remaining_nm > 5
    assert path_nm(planned.remaining) == planned.remaining_nm


def test_miami_snaps_to_government_cut():
    land = fake_gulf()
    planned = plan_path(25.7788, -80.1785, land, prefer_route_id="miami")
    assert planned.route_id == "miami"
    assert planned.remaining_nm > 5
    assert path_nm(planned.remaining) == planned.remaining_nm


def test_stale_miami_preference_does_not_stick_to_tampa_ship():
    land = fake_gulf()
    planned = plan_path(27.9420, -82.4460, land, prefer_route_id="miami")
    assert planned.route_id != "miami"
    assert planned.route_id == "tampa"


def test_brooklyn_cog_north_is_inbound():
    from app.planner import fairway_inbound, nearest_route

    r, idx, _d = nearest_route(40.5900, -74.0450)
    assert r is not None and r.id in {"brooklyn", "cape_liberty"}
    assert fairway_inbound(r.coords, idx, 40.5900, -74.0450, 10) is True
    assert fairway_inbound(r.coords, idx, 40.5900, -74.0450, 180) is False
    assert fairway_inbound(r.coords, idx, 40.5900, -74.0450, None) is None


def test_observations_feed_one_global_opening_model():
    from app.calibration import opening_model

    model = opening_model()
    assert model.samples >= 1
    assert model.threshold_nm == 9.53
    assert model.transit_speed_kt == 10.9
    assert model.staff_lag_min == 0.0
    fundy = opening_model("saint_john")
    assert fundy.threshold_nm == 5.75


def test_canaveral_channel_is_not_called_open():
    from app.calibration import opening_model
    from app.geo import land_index
    from app.predict import predict

    assert opening_model("canaveral").threshold_nm == 5.8
    # Where Utopia was when the 3 nm line said open and the tables were still closed.
    in_channel = predict(
        "311001259",
        land_index(),
        28.36229,
        -80.51333,
        sog=14.4,
        cog=129.6,
        destination="BSNAS",
        prefer_route_id="canaveral",
    )
    assert in_channel.status != "open"
    assert in_channel.eta_min is not None and in_channel.eta_min > 10
    assert "should be open" not in in_channel.status_label.lower()
    offshore = predict(
        "311001259",
        land_index(),
        28.3400,
        -80.2800,
        sog=14.0,
        cog=120.0,
        prefer_route_id="canaveral",
    )
    assert offshore.status == "open"


def test_utopia_off_the_fairway_still_uses_canaveral():
    """Dead reckoning left the drawn channel, so the fairway snap missed."""
    from datetime import datetime, timezone

    from app.geo import land_index
    from app.predict import predict

    off = predict(
        "311001259",
        land_index(),
        28.32635,
        -80.46477,
        sog=11.1,
        cog=130.5,
        destination="BSNAS",
        now=datetime(2026, 9, 28, 21, 0, tzinfo=timezone.utc),
    )
    assert off.threshold_nm == 5.8
    assert off.route_id == "canaveral"
    assert off.status == "open"


def test_saint_john_fairway_is_stored():
    route = route_by_id("saint_john")
    assert route is not None
    from app.geo import land_index
    from app.planner import plan_path

    planned = plan_path(
        45.2690,
        -66.0630,
        land_index(),
        cog=175.0,
        prefer_route_id="saint_john",
        threshold_nm=9.53,
    )
    assert planned.route_id == "saint_john"
    assert planned.remaining_nm > 8


def test_off_centerline_remaining_does_not_include_the_join():
    from app.geo import land_index
    from app.planner import path_nm, plan_path

    land = land_index()
    # ~2 nm west of the stored Saint John centerline, same as tonight's inferred fix.
    planned = plan_path(
        45.1596,
        -66.1004,
        land,
        cog=193.6,
        prefer_route_id="saint_john",
        threshold_nm=5.75,
    )
    assert planned.route_id == "saint_john"
    assert planned.used_greedy is True
    assert planned.remaining_nm < 3
    assert path_nm(planned.remaining) == planned.remaining_nm

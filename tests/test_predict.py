from shapely.geometry import Polygon

from app.geo import LandIndex
from app.predict import predict
from app.worker import _next_tag


def land() -> LandIndex:
    return LandIndex.from_polygons([
        Polygon([
            (-80.0, 25.0),
            (-82.40, 25.0),
            (-82.40, 29.5),
            (-80.0, 29.5),
            (-80.0, 25.0),
        ])
    ])


def test_docked_does_not_claim_live_eta():
    p = predict("311001178", land(), 27.9420, -82.4460, sog=0.2, prefer_route_id="tampa")
    assert p.status == "waiting_to_sail"
    assert p.eta_min is None
    assert p.eta_after_sailaway_min > 30


def test_moving_sets_live_eta():
    p = predict("311001178", land(), 27.9420, -82.4460, sog=8.0, cog=180, prefer_route_id="tampa")
    assert p.status in {"underway_closed", "open_soon"}
    assert p.eta_min is not None
    assert p.moving


def test_cococay_exception():
    p = predict("311001178", land(), 25.8240, -77.9360, sog=0.0)
    assert p.status == "open_exception"


def test_alert_sequence():
    waiting = predict("311001178", land(), 27.9420, -82.4460, sog=0.0, prefer_route_id="tampa")
    assert _next_tag(None, waiting) == "waiting"
    moving = predict("311001178", land(), 27.9420, -82.4460, sog=8.0, prefer_route_id="tampa")
    assert _next_tag("waiting", moving) == "moving"
    assert _next_tag("moving", moving) is None


def test_docked_is_eligible_and_estimates_sailaway():
    p = predict("311001178", land(), 27.9420, -82.4460, sog=0.2, prefer_route_id="tampa")
    assert p.eligible is True
    assert p.eligibility == "eligible_docked"
    assert "Eligible" in p.watch_reason
    assert p.move_eta_label


def test_already_outside_is_not_eligible():
    p = predict("311001178", land(), 25.5, -79.5, sog=16.0)
    assert p.status == "open"
    assert p.moving
    assert p.eligible is False
    assert "casino & shops should be open" in p.status_label.lower()
    assert p.eligibility == "already_open"
    assert _next_tag(None, p) == "outside"
    assert _next_tag("moving", p) == "open"


def test_no_fix_does_not_fake_a_berth():
    p = predict("311001178", land(), None, None)
    assert p.status == "no_fix"
    assert p.lat is None
    assert p.eligible is True


def test_undock_crawl_does_not_set_four_hour_eta():
    from app.predict import OPEN_LAG_MIN, _hours

    hours, how = _hours(11.4, 15.1, sog=4.0, moving=True)
    eta = hours * 60.0 + OPEN_LAG_MIN
    assert how == "accel_split"
    assert 100 < eta < 180
    slow_constant = (11.4 + 15.1) / 4.0 * 60.0 + OPEN_LAG_MIN
    assert eta < slow_constant * 0.5
    fast, _ = _hours(11.4, 15.1, sog=16.0, moving=True)
    assert fast * 60.0 + OPEN_LAG_MIN < eta


def test_all_ports_use_observed_global_transit_profile():
    from app.predict import OPEN_LAG_MIN, _speed_plan

    plan = _speed_plan(4.5, 0.0, sog=4.7, moving=True, route_id="boston")
    eta = plan.hours * 60.0 + OPEN_LAG_MIN
    assert plan.channel_kt == 10.9
    assert plan.how == "accel_split"
    assert 33 < eta < 36


def test_atlantic_clock_is_an_hour_ahead_of_eastern():
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from app.predict import _clock_zone, _eta_clock

    assert _clock_zone(45.16, -66.10) in {"America/Halifax", "America/Moncton"}
    assert _clock_zone(42.35, -71.03) == "America/New_York"
    ship = _eta_clock(0, -66.10, 45.16)
    halifax = datetime.now(ZoneInfo("America/Halifax")).strftime("%I:%M %p").lstrip("0")
    eastern = datetime.now(ZoneInfo("America/New_York")).strftime("%I:%M %p").lstrip("0")
    assert ship == halifax
    assert halifax != eastern


def test_saint_john_uses_staff_opening_line():
    from datetime import datetime, timezone

    from app.geo import land_index
    from app.predict import predict

    p = predict(
        "311000983",
        land_index(),
        45.1596,
        -66.1004,
        sog=9.1,
        cog=193.6,
        destination="Halifax",
        now=datetime(2026, 9, 24, 21, 0, tzinfo=timezone.utc),
    )
    assert p.route_id == "saint_john"
    assert p.status != "arriving"
    assert p.inbound is not True
    assert p.eta_min is not None and 6 < p.eta_min < 16
    assert p.remaining_nm is not None and p.remaining_nm < 3


def test_last_port_keeps_saint_john_open_off_the_fairway():
    from datetime import datetime, timezone

    from app.geo import land_index
    from app.predict import predict

    p = predict(
        "311000983",
        land_index(),
        44.6422,
        -66.3284,
        sog=9.7,
        cog=192.2,
        destination="Halifax",
        now=datetime(2026, 9, 24, 21, 0, tzinfo=timezone.utc),
    )
    assert p.route_id == "saint_john"
    assert p.status == "open"
    assert p.eta_min == 0.0


def test_miami_government_cut_is_not_past_the_line():
    """50m land has no Miami Beach, so the inlet once measured 3.5 nm offshore."""
    from datetime import datetime, timezone

    from app.geo import land_index
    from app.predict import predict

    now = datetime(2026, 11, 8, 23, 5, tzinfo=timezone.utc)
    inlet = predict(
        "311001056", land_index(), 25.7661, -80.13901, sog=9.0, cog=110.0,
        destination="DO POP", now=now,
    )
    assert inlet.route_id == "miami"
    assert inlet.dist_to_land_nm < 1.0
    assert inlet.status in {"underway_closed", "open_soon"}
    assert inlet.remaining_nm > 3.0

    offshore = predict(
        "311001056", land_index(), 25.7585, -80.0680, sog=15.0, cog=110.0,
        destination="DO POP", now=now,
    )
    assert offshore.status == "open"


def test_resilient_lady_docking_at_puerto_plata_is_an_arrival():
    from datetime import datetime, timezone

    from app.geo import land_index
    from app.predict import predict

    # 8:15 AM ET, 10 Nov 2026: crawling the last mile to the Puerto Plata pier.
    p = predict(
        "311001056", land_index(), 19.8126, -70.6913, sog=7.1, cog=150.0,
        destination="Puerto Plata, Dominican Rep",
        now=datetime(2026, 11, 10, 13, 15, tzinfo=timezone.utc),
    )
    assert p.status == "arriving"
    assert p.inbound is True
    assert p.next_port == "Puerto Plata"


def test_docked_note_uses_the_published_sailaway():
    from datetime import datetime, timezone

    from app.geo import land_index
    from app.predict import predict

    # 2:30 PM in Puerto Plata; the itinerary says 7:00 PM, not a 4pm guess.
    p = predict(
        "311001056", land_index(), 19.8037, -70.7001, sog=0.0, nav_status=5,
        destination="DO POP", now=datetime(2026, 11, 10, 18, 30, tzinfo=timezone.utc),
    )
    assert p.status == "waiting_to_sail"
    assert p.move_eta_min == 270.0
    assert "7:00 PM" in p.move_eta_label

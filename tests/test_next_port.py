from datetime import datetime, timezone

from app.next_port import approaching_port, heading_next_port, resolve_next_port, scheduled_approach_port
from app.ports import find_port


def test_current_valiant_itinerary_overrides_stale_ais_destination():
    port, source = resolve_next_port(
        "311000983",
        42.3504,
        -70.9338,
        27.0,
        "New York, United States",
        now=datetime(2026, 9, 22, 1, 15, tzinfo=timezone.utc),
    )
    assert port == "Portland, Maine"
    assert source == "itinerary"


def test_itinerary_last_port_is_the_call_already_made():
    from app.next_port import itinerary_last_port

    assert (
        itinerary_last_port("311000983", now=datetime(2026, 9, 23, 23, 0, tzinfo=timezone.utc))
        == "Saint John"
    )


def test_docked_canaveral_does_not_invent_charleston():
    port, source = resolve_next_port(
        "311001259",
        28.4088,
        -80.6103,
        0.0,
        "USPCV",
        now=datetime(2026, 9, 28, 17, 0, tzinfo=timezone.utc),
        sog=0.0,
    )
    assert port == "Nassau"
    assert source == "itinerary"


def test_heading_fallback_rejects_port_behind_ship():
    assert heading_next_port(42.3504, -70.9338, 27.0) == "Portland, Maine"


def test_miami_arrival_heading_does_not_invent_tampa():
    port, source = resolve_next_port(
        "249193000",
        25.78006,
        -80.17269,
        295.9,
        "DOPOP",
        sog=6.9,
    )
    assert port != "Tampa"
    assert source != "heading"


def test_approaching_halifax_from_25nm_out():
    halifax = find_port("Halifax")
    saint_john = find_port("Saint John")
    assert approaching_port(44.42, -64.00, 55.0, halifax, last_port=saint_john)
    assert not approaching_port(45.16, -66.10, 194.0, halifax, last_port=saint_john)
    assert not approaching_port(45.16, -66.10, 194.0, saint_john)


def test_scheduled_approach_uses_next_call_before_arrival_time():
    morning = datetime(2026, 9, 25, 9, 30, tzinfo=timezone.utc)
    port = scheduled_approach_port("311000983", 44.42, -64.00, 55.0, now=morning)
    assert port is not None and port.id == "halifax"


def test_scheduled_approach_still_halifax_when_clock_already_ticked():
    after_eta = datetime(2026, 9, 25, 12, 30, tzinfo=timezone.utc)
    port = scheduled_approach_port("311000983", 44.50, -63.70, 40.0, now=after_eta)
    assert port is not None and port.id == "halifax"


def test_docked_in_halifax_is_not_still_arriving():
    evening = datetime(2026, 9, 25, 21, 0, tzinfo=timezone.utc)
    port = scheduled_approach_port(
        "311000983", 44.6355, -63.5487, 233.8, now=evening
    )
    assert port is None

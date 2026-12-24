"""Resolve the next cruise port without blindly trusting stale AIS text."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.geo import GEOD, nm_between
from app.planner import heading_delta
from app.ports import CruisePort, all_ports, coords_by_name, find_port

_ITINERARIES_PATH = Path(__file__).resolve().parent.parent / "data" / "itineraries.json"


def _itineraries() -> list[dict]:
    try:
        return json.loads(_ITINERARIES_PATH.read_text())
    except (OSError, ValueError, TypeError):
        return []


def _parse_time(value: str) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def itinerary_next_port(mmsi: str, now: datetime | None = None) -> str | None:
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    for sailing in _itineraries():
        if str(sailing.get("mmsi") or "") != str(mmsi):
            continue
        arrivals = []
        for call in sailing.get("calls") or []:
            arrival = _parse_time(call.get("arrival"))
            if arrival and call.get("port"):
                arrivals.append((arrival, str(call["port"])))
        future = [(arrival, port) for arrival, port in arrivals if arrival > now]
        if future:
            return min(future, key=lambda item: item[0])[1]
    return None


def itinerary_departure(
    mmsi: str, port_id: str, now: datetime | None = None
) -> datetime | None:
    """Departure for the current call at `port_id`, even if that time is still ahead.

    None when this ship has no scheduled call here. A future time means stay
    on the berth; the caller must not substitute an earlier guess.
    """
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    for sailing in _itineraries():
        if str(sailing.get("mmsi") or "") != str(mmsi):
            continue
        calls = list(sailing.get("calls") or [])
        for i, call in enumerate(calls):
            port = find_port(str(call.get("port") or ""))
            if port is None or port.id != port_id:
                continue
            departed = _parse_time(call.get("departure"))
            if departed is None:
                continue
            if i + 1 < len(calls):
                arrival = _parse_time(calls[i + 1].get("arrival"))
                if arrival is not None and arrival <= now:
                    continue
            return departed
    return None


def scheduled_departure(
    mmsi: str, port_id: str, now: datetime | None = None
) -> datetime | None:
    """When this ship was scheduled to leave `port_id`, if that time has passed."""
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    departed = itinerary_departure(mmsi, port_id, now=now)
    if departed is None or departed > now:
        return None
    return departed


# Long enough for a late sailaway. Not so long that the next morning's
# arrival is still treated as yesterday's departure.
DEPARTURE_HOLD = timedelta(hours=3)


def active_departure(
    mmsi: str,
    lat: float | None,
    lon: float | None,
    now: datetime | None = None,
) -> tuple[CruisePort, datetime] | None:
    """Published sailaway in progress for the harbor the ship is still in.

    Heading inside the basin is not the schedule. Once the published departure
    time has been reached and nothing says the call was delayed, turns toward
    the pier are still that departure.
    """
    if lat is None or lon is None:
        return None
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    found: tuple[CruisePort, datetime] | None = None
    for sailing in _itineraries():
        if str(sailing.get("mmsi") or "") != str(mmsi):
            continue
        calls = list(sailing.get("calls") or [])
        for i, call in enumerate(calls):
            port = find_port(str(call.get("port") or ""))
            departed = _parse_time(call.get("departure"))
            if port is None or departed is None:
                continue
            if nm_between((lat, lon), port.point) > STILL_LEAVING_NM:
                continue
            end = departed + DEPARTURE_HOLD
            if i + 1 < len(calls):
                nxt = _parse_time((calls[i + 1] or {}).get("arrival"))
                if nxt is not None and nxt < end:
                    end = nxt
            if departed <= now < end:
                found = (port, departed)
    return found


def itinerary_last_port(mmsi: str, now: datetime | None = None) -> str | None:
    """Most recent port call that has already happened on the current voyage."""
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    for sailing in _itineraries():
        if str(sailing.get("mmsi") or "") != str(mmsi):
            continue
        past = []
        for call in sailing.get("calls") or []:
            arrival = _parse_time(call.get("arrival"))
            if arrival and call.get("port") and arrival <= now:
                past.append((arrival, str(call["port"])))
        if past:
            return max(past, key=lambda item: item[0])[1]
    return None


def _bearing_to(lat: float, lon: float, point: tuple[float, float]) -> float:
    azimuth, _, _ = GEOD.inv(lon, lat, point[1], point[0])
    return azimuth % 360.0


# Far enough offshore to catch a harbor approach, not a day-away sea leg.
APPROACH_NM = 50.0
STILL_LEAVING_NM = 22.0
NEAR_PIER_NM = 12.0
APPROACH_HEADING_DEG = 80.0
# Catalog pins are often a few cables off the real berth. Inside this, the
# last call is "we're here", not "we're still arriving".
IN_HARBOR_NM = 2.5


def approaching_port(
    lat: float | None,
    lon: float | None,
    cog: float | None,
    port: CruisePort | None,
    *,
    last_port: CruisePort | None = None,
) -> bool:
    """True when this ship is coming into `port`, not leaving the previous one."""
    if lat is None or lon is None or port is None:
        return False
    distance = nm_between((lat, lon), port.point)
    if distance > APPROACH_NM:
        return False
    # On the pin / leaving the berth is a sailaway, not an inbound.
    if distance < 0.35:
        return False
    if last_port is not None and last_port.id != port.id:
        d_last = nm_between((lat, lon), last_port.point)
        if d_last <= STILL_LEAVING_NM and d_last < distance:
            return False
    to_berth = _bearing_to(lat, lon, port.point)
    if cog is None:
        return distance <= NEAR_PIER_NM or last_port is None or last_port.id != port.id
    delta = heading_delta(cog, to_berth)
    if distance <= NEAR_PIER_NM:
        return delta < 90.0
    return delta <= APPROACH_HEADING_DEG


def scheduled_approach_port(
    mmsi: str,
    lat: float | None,
    lon: float | None,
    cog: float | None,
    now: datetime | None = None,
) -> CruisePort | None:
    """Itinerary port the ship is actually steaming into (next call, or a late last call)."""
    last = find_port(itinerary_last_port(mmsi, now=now))
    nxt = find_port(itinerary_next_port(mmsi, now=now))
    if nxt and approaching_port(lat, lon, cog, nxt, last_port=last):
        return nxt
    if last and approaching_port(lat, lon, cog, last):
        d_last = nm_between((lat, lon), last.point)
        if d_last > IN_HARBOR_NM:
            return last
    return None


def heading_next_port(
    lat: float | None,
    lon: float | None,
    cog: float | None,
) -> str | None:
    """Pick a plausible cruise port ahead, never one behind the vessel."""
    if lat is None or lon is None or cog is None:
        return None
    candidates: list[tuple[float, str]] = []
    for name, point in coords_by_name().items():
        distance = nm_between((lat, lon), point)
        if distance < 20.0 or distance > 500.0:
            continue
        delta = heading_delta(cog, _bearing_to(lat, lon, point))
        if delta > 45.0:
            continue
        # Heading dominates; distance breaks ties between ports on the course.
        candidates.append((delta * 3.0 + distance / 50.0, name))
    return min(candidates)[1] if candidates else None


def harbor_here(lat: float | None, lon: float | None) -> CruisePort | None:
    """Port the ship is already sitting in. A bow heading is not a destination."""
    if lat is None or lon is None:
        return None
    best: CruisePort | None = None
    best_d = IN_HARBOR_NM
    for port in all_ports():
        distance = nm_between((lat, lon), port.point)
        if distance <= best_d:
            best, best_d = port, distance
    return best


def resolve_next_port(
    mmsi: str,
    lat: float | None,
    lon: float | None,
    cog: float | None,
    ais_destination: str | None,
    now: datetime | None = None,
    sog: float | None = None,
) -> tuple[str | None, str | None]:
    scheduled = itinerary_next_port(mmsi, now=now)
    if scheduled:
        return scheduled, "itinerary"

    here = harbor_here(lat, lon)
    moving = sog is not None and sog >= 1.0
    # A bow heading inside the harbor is the turn into the berth, not the next port.
    if moving and here is None:
        inferred = heading_next_port(lat, lon, cog)
        if inferred:
            return inferred, "heading"

    cleaned = (ais_destination or "").strip()
    named = find_port(cleaned)
    if named and (here is None or named.id != here.id):
        return named.name, "ais"
    if cleaned and named is None:
        return cleaned, "ais"
    return None, None

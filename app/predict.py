"""Turn a live/assumed fix into casino-open ETA + tracking eligibility."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app.calibration import opening_model
from app.catalog import ship_by_mmsi
from app.geo import LandIndex, bearing, nm_between
from app.next_port import (
    STILL_LEAVING_NM,
    active_departure,
    approaching_port,
    itinerary_departure,
    itinerary_last_port,
    resolve_next_port,
    scheduled_approach_port,
)
from app.planner import SNAP_NM, THRESHOLD_NM, heading_delta, nearest_route, past_open_boundary, plan_path
from app.port_routes import near_route, route_by_id, route_from_text, same_harbor
from app.ports import clock_zone, find_port, nearest_port
from app.sailaway import estimate_move
from app.zones import zone_at

CHANNEL_KT = 14.0
SEA_KT = 20.0
RAMP_NM = 2.0
OPEN_LAG_MIN = 5.0
MOVING_SOG = 3.0
DOCK_SOG = 1.0
NAV_DOCKED = {1, 5}

NAV_LABEL = {
    0: "underway",
    1: "at anchor",
    2: "not under command",
    3: "restricted maneuverability",
    4: "constrained by draught",
    5: "moored",
    6: "aground",
    8: "underway sailing",
}


@dataclass
class Prediction:
    mmsi: str
    name: str
    line: str
    lat: float | None
    lon: float | None
    sog: float | None
    cog: float | None
    dist_to_land_nm: float | None
    remaining_nm: float | None
    eta_min: float | None
    eta_after_sailaway_min: float | None
    status: str
    status_label: str
    moving: bool
    path_predicted: list[list[float]]
    crossing: list[float] | None
    route_id: str | None
    route_name: str | None
    note: str
    exception_zone: str | None
    ais_age_s: float | None
    used_greedy: bool
    channel_nm: float | None
    sea_nm: float | None
    threshold_nm: float = THRESHOLD_NM
    eligible: bool = False
    eligibility: str = "no_fix"
    watch_reason: str = ""
    move_eta_min: float | None = None
    move_eta_label: str | None = None
    nav_status: int | None = None
    nav_label: str | None = None
    destination: str | None = None
    next_port: str | None = None
    next_port_source: str | None = None
    fix_source: str | None = None
    inbound: bool | None = None
    assume_channel_kt: float | None = None
    assume_sea_kt: float | None = None
    eta_local: str | None = None
    extras: dict = field(default_factory=dict)

    def public(self) -> dict:
        d = asdict(self)
        d.pop("extras", None)
        return d


@dataclass
class SpeedPlan:
    hours: float
    how: str
    channel_kt: float
    sea_kt: float


def _speed_plan(
    channel_nm: float,
    sea_nm: float,
    sog: float | None,
    moving: bool,
    route_id: str | None = None,
) -> SpeedPlan:
    """Time to estimated opening, using the global observed transit profile."""
    target_kt = opening_model(route_id).transit_speed_kt
    channel_kt = target_kt
    sea_target_kt = target_kt
    ramp_distance = RAMP_NM
    if moving and sog and sog >= MOVING_SOG:
        ch_kt = max(sog, channel_kt)
        sea_kt = max(sog, sea_target_kt)
        if channel_nm > 0.05 and sog < channel_kt - 0.3:
            ramp_nm = min(ramp_distance, max(channel_nm, 0.0))
            rest_ch = max(channel_nm - ramp_nm, 0.0)
            avg_ramp = (sog + channel_kt) / 2.0
            hours = ramp_nm / max(avg_ramp, 3.0) + rest_ch / channel_kt + sea_nm / sea_target_kt
            return SpeedPlan(hours, "accel_split", channel_kt, sea_target_kt)
        if channel_nm <= 0.05 and sea_nm > 0.0 and sog < sea_target_kt - 0.3:
            ramp_nm = min(ramp_distance, sea_nm)
            rest_sea = max(sea_nm - ramp_nm, 0.0)
            avg_ramp = (sog + sea_target_kt) / 2.0
            hours = ramp_nm / max(avg_ramp, 3.0) + rest_sea / sea_target_kt
            return SpeedPlan(hours, "accel_sea", sea_target_kt, sea_target_kt)
        if channel_nm > 0.3 and sog < sea_kt:
            return SpeedPlan(channel_nm / ch_kt + sea_nm / sea_kt, "live_split", ch_kt, sea_kt)
        return SpeedPlan((channel_nm + sea_nm) / max(sog, 3.0), "live_sog", ch_kt, sea_kt)
    return SpeedPlan(
        channel_nm / channel_kt + sea_nm / sea_target_kt,
        "typical_profile",
        channel_kt,
        sea_target_kt,
    )


def _hours(channel_nm: float, sea_nm: float, sog: float | None, moving: bool) -> tuple[float, str]:
    plan = _speed_plan(channel_nm, sea_nm, sog, moving)
    return plan.hours, plan.how


def _docked(sog: float | None, nav_status: int | None) -> bool:
    # AIS often keeps "at anchor" / "moored" for minutes after they start crawling.
    if sog is not None and sog >= DOCK_SOG:
        return False
    if nav_status in NAV_DOCKED:
        return True
    return sog is not None and sog < DOCK_SOG


def _clock_zone(lat: float | None, lon: float | None, last=None) -> str:
    return clock_zone(lat, lon, last=last)


def _eta_clock(
    eta_min: float | None,
    lon: float | None,
    lat: float | None = None,
    last=None,
) -> str | None:
    if eta_min is None:
        return None
    when = datetime.now(ZoneInfo(clock_zone(lat, lon, last=last))) + timedelta(minutes=eta_min)
    return when.strftime("%I:%M %p").lstrip("0")


def _scheduled_move(mmsi: str, port, now: datetime | None) -> tuple[float | None, str | None]:
    """Minutes to the published departure from the port they're sitting in."""
    if port is None:
        return None, None
    when = itinerary_departure(mmsi, port.id, now=now)
    now_utc = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    if when is None or when <= now_utc:
        return None, None
    clock = when.astimezone(ZoneInfo(port.tz)).strftime("%I:%M %p").lstrip("0")
    mins = round((when - now_utc).total_seconds() / 60.0)
    return float(mins), f"scheduled sailaway {clock} local. ~{mins} min if they leave on time."


def _blank(**kwargs) -> Prediction:
    base = dict(
        mmsi="",
        name="",
        line="",
        lat=None,
        lon=None,
        sog=None,
        cog=None,
        dist_to_land_nm=None,
        remaining_nm=None,
        eta_min=None,
        eta_after_sailaway_min=None,
        status="no_fix",
        status_label="No position yet",
        moving=False,
        path_predicted=[],
        crossing=None,
        route_id=None,
        route_name=None,
        note="",
        exception_zone=None,
        ais_age_s=None,
        used_greedy=False,
        channel_nm=None,
        sea_nm=None,
    )
    base.update(kwargs)
    return Prediction(**base)


def predict(
    mmsi: str,
    land: LandIndex,
    lat: float | None,
    lon: float | None,
    sog: float | None = None,
    cog: float | None = None,
    ais_age_s: float | None = None,
    prefer_route_id: str | None = None,
    nav_status: int | None = None,
    destination: str | None = None,
    fix_source: str | None = None,
    now: datetime | None = None,
) -> Prediction:
    meta = ship_by_mmsi(mmsi)
    nav_label = NAV_LABEL.get(nav_status) if nav_status is not None else None
    common = dict(
        mmsi=mmsi,
        name=meta["name"],
        line=meta["line"],
        lat=lat,
        lon=lon,
        sog=sog,
        cog=cog,
        ais_age_s=ais_age_s,
        nav_status=nav_status,
        nav_label=nav_label,
        destination=destination,
        fix_source=fix_source,
    )
    if lat is None or lon is None:
        return _blank(
            **common,
            status="no_fix",
            status_label="Waiting for live AIS",
            note="Clicked ship is queued on AIS. Map jumps to it as soon as a fix lands — we will not fake a Miami berth.",
            eligibility="no_fix",
            eligible=True,
            watch_reason="Eligible to watch. We'll lock the position, then ntfy when they start moving.",
            route_id=prefer_route_id,
        )

    z = zone_at(lat, lon)
    dist = land.dist_nm(lat, lon)
    moving = bool(sog is not None and sog >= MOVING_SOG)

    if z and z.kind == "open_in_port":
        return _blank(
            **common,
            dist_to_land_nm=round(dist, 2),
            remaining_nm=0.0,
            eta_min=0.0,
            eta_after_sailaway_min=0.0,
            status="open_exception",
            status_label=f"Private island — {z.name}",
            moving=moving,
            path_predicted=[[lat, lon]],
            crossing=[lat, lon],
            note=f"{z.name} can keep the casino open in port. The normal opening estimate does not apply.",
            exception_zone=z.id,
            channel_nm=0.0,
            sea_nm=0.0,
            eligibility="open_in_port",
            eligible=False,
            watch_reason=f"Not a sailaway watch — {z.name} is an in-port exception. Casino can already be open.",
        )

    last_port = find_port(itinerary_last_port(mmsi, now=now))
    next_port, next_port_source = resolve_next_port(
        mmsi, lat, lon, cog, destination, now=now, sog=sog
    )
    next_named = find_port(next_port)
    approach_port = scheduled_approach_port(mmsi, lat, lon, cog, now=now)
    if approach_port is None and next_port_source != "itinerary":
        # No itinerary and no drawn fairway (Cozumel): steaming at the AIS
        # destination is still the arrival, not a sailaway from the open sea.
        # A short hop (St. Thomas -> San Juan) is still leaving the port behind.
        dest_port = find_port(destination)
        behind = last_port or nearest_port(lat, lon, max_nm=STILL_LEAVING_NM)
        if dest_port and approaching_port(lat, lon, cog, dest_port, last_port=behind):
            approach_port = dest_port
    common["next_port"] = next_port
    common["next_port_source"] = next_port_source
    chosen, _, snap_d = nearest_route(lat, lon)
    in_last = bool(
        last_port and nm_between((lat, lon), last_port.point) <= 8.0
    )
    route_hint = prefer_route_id
    # Don't keep the previous call's opening line while steaming into the next one.
    if approach_port:
        route_hint = approach_port.id
    elif in_last:
        route_hint = last_port.id
    elif chosen is not None and snap_d <= SNAP_NM:
        route_hint = chosen.id
    if route_hint is None and last_port:
        route_hint = last_port.id
    if route_hint is None:
        route_hint = route_from_text(itinerary_last_port(mmsi, now=now) or "", lat, lon)
    # No itinerary and off the drawn fairway: still use the harbor they just left.
    # Otherwise the Boston line (9.5 nm) takes over and the countdown jumps late.
    if route_hint is None:
        near = nearest_port(lat, lon, max_nm=20.0)
        if near is not None:
            route_hint = near.id
    model = opening_model(route_hint)
    plan_prefer = prefer_route_id
    if in_last:
        plan_prefer = last_port.id if route_by_id(last_port.id) else None
    planned = plan_path(
        lat,
        lon,
        land,
        cog=cog,
        prefer_route_id=plan_prefer or (route_hint if route_by_id(route_hint or "") else None),
        threshold_nm=model.threshold_nm,
    )
    route_id = planned.route_id or route_hint
    route_name = planned.route_name
    if route_name is None:
        if approach_port and approach_port.id == route_id:
            route_name = approach_port.name
        elif last_port and last_port.id == route_id:
            route_name = last_port.name
        elif route_id:
            named = route_by_id(route_id)
            route_name = named.name if named else None
            if route_name is None:
                catalog = find_port(route_id)
                route_name = catalog.name if catalog else None
    speeds = _speed_plan(planned.channel_nm, planned.sea_nm, sog, moving, route_id)
    hours, how = speeds.hours, speeds.how
    open_lag_min = model.staff_lag_min
    eta_min = hours * 60.0 + open_lag_min
    outside = past_open_boundary(
        lat, lon, land, planned.route_id, threshold_nm=model.threshold_nm
    )
    dest_route = route_from_text(destination, lat, lon)
    inbound = planned.inbound
    if approach_port:
        inbound = True
    # AIS destination is the *next* port. Only treat it as arriving when the
    # ship is actually near that harbor — otherwise Boston→NYC looks inbound.
    if inbound is None and dest_route and near_route(lat, lon, dest_route):
        if planned.route_id is None or same_harbor(dest_route, planned.route_id):
            berth = planned.berth_nm
            if berth is None:
                r = route_by_id(dest_route)
                berth = nm_between((lat, lon), r.coords[0]) if r else 99.0
            if berth > 1.0:
                inbound = True

    # Heading away from the berth is a departure. The old half-mile gate kept
    # a ship that had already passed the pin marked as arriving.
    if inbound and cog is not None:
        target = approach_port.point if approach_port else None
        if target is None and planned.route_id and planned.berth_nm is not None:
            route = route_by_id(planned.route_id)
            if route:
                target = route.coords[0]
        if target is not None:
            d_tgt = nm_between((lat, lon), target)
            to_berth = bearing((lat, lon), target)
            away = heading_delta(cog, to_berth) >= 90
            underway = sog is not None and sog >= DOCK_SOG
            if away and d_tgt > 0.05 and (d_tgt > 0.5 or underway):
                inbound = False

    # The published departure wins over the bow. A 4:45pm sailaway with no
    # delay is leaving, even when the turn points back at the pier.
    sailaway = active_departure(mmsi, lat, lon, now)
    if sailaway is not None:
        port, _when = sailaway
        # Miles out and pointed at the pier is the arrival, even if a published
        # departure time for this harbor has already passed.
        offshore_arrival = planned.inbound is True and nm_between((lat, lon), port.point) > 3.0
        if not offshore_arrival:
            inbound = False

    berth_nm = planned.berth_nm
    if berth_nm is None and approach_port:
        berth_nm = round(nm_between((lat, lon), approach_port.point), 2)
    elif berth_nm is None and next_named:
        berth_nm = round(nm_between((lat, lon), next_named.point), 2)

    if outside:
        return _blank(
            **common,
            dist_to_land_nm=round(dist, 2),
            remaining_nm=round(planned.remaining_nm, 2),
            eta_min=0.0,
            eta_after_sailaway_min=0.0,
            status="open",
            status_label=(
                "Underway — past estimate; casino & shops should be open"
                if moving
                else "Past estimate — casino & shops should be open"
            ),
            moving=moving,
            path_predicted=[[lat, lon]],
            crossing=list(planned.crossing) if planned.crossing else [lat, lon],
            route_id=route_id,
            route_name=route_name,
            note=(
                f"{dist:.1f} nm from land"
                + (f" at {sog:.0f} kt" if sog else "")
                + ". Past the geofence — casino & shops should already be open."
                + (f" Next port: {next_port}." if next_port else "")
            ),
            channel_nm=round(planned.channel_nm, 2),
            sea_nm=round(planned.sea_nm, 2),
            eligibility="already_open",
            eligible=False,
            watch_reason="Already past the estimated opening point — no sailaway watch needed.",
            threshold_nm=model.threshold_nm,
            extras={"speed_model": how},
            inbound=inbound,
        )

    move_eta, move_label = (None, None)
    if not moving:
        move_eta, move_label = _scheduled_move(mmsi, last_port if in_last else None, now)
        if move_label is None:
            move_eta, move_label = estimate_move(route_id, lon)

    docked = _docked(sog, nav_status)
    arriving = bool(inbound) and not docked
    # Crawl off the berth is still sailaway. Don't wait for 3 kt — that's when
    # the first ntfy should already have fired.
    if not arriving and not docked and sog is not None and sog >= DOCK_SOG:
        moving = True
    path_pts = planned.remaining
    remaining_show = planned.remaining_nm

    if arriving:
        status, label = "arriving", "Arriving — casino & shops stay closed"
        to_berth = berth_nm if berth_nm is not None else remaining_show
        remaining_show = to_berth
        if planned.approach:
            path_pts = planned.approach
        destbit = f" Bound for {next_port}." if next_port else ""
        note = (
            f"Coming in via {route_name or 'the fairway'}, not leaving. "
            f"~{to_berth:.1f} nm to the pier.{destbit} "
            f"Casino and shops stay closed. Watch stays on for the next sailaway "
            f"(~{eta_min:.0f} min to tables after they leave)."
        )
        eta_show = None
        eligibility = "eligible_arriving"
        watch_reason = "Eligible. They're arriving, not sailing. ntfy that they're coming in, then when they leave the berth."
        eligible = True
    elif moving:
        status, label = "underway_closed", "Underway — before estimated opening point"
        note = (
            f"Eligible. Casino and shops still closed. {planned.remaining_nm:.1f} nm of fairway left "
            f"via {route_name or 'water-only path'} "
            f"({planned.channel_nm:.1f} nm channel + {planned.sea_nm:.1f} nm to the line)"
            + (f", plus ~{open_lag_min:.0f} min staff lag." if open_lag_min else ".")
        )
        if how in {"accel_split", "accel_sea"} and sog is not None:
            note += f" AIS is {sog:.0f} kt now — ETA models acceleration toward ~{speeds.channel_kt:.0f} kt."
            if planned.sea_nm > 0.1 and abs(speeds.sea_kt - speeds.channel_kt) > 0.5:
                note += f" It uses ~{speeds.sea_kt:.0f} kt for the later sea leg."
        elif sog is not None and sog + 0.5 < speeds.sea_kt:
            note += f" ETA uses ~{speeds.channel_kt:.0f} kt through the remaining harbor path."
            if planned.sea_nm > 0.1:
                note += f" It uses ~{speeds.sea_kt:.0f} kt for the sea leg."
        clock = _eta_clock(eta_min, lon, lat, last=last_port)
        if clock:
            note += f" That's about {clock}."
        eta_show = eta_min
        eligibility = "eligible_underway"
        watch_reason = f"Eligible. They're moving. ntfy ~15 min before tables, then when they should be open (~{eta_min:.0f} min)."
        if eta_min <= 20:
            status, label = "open_soon", "Tables in under 20 minutes"
            watch_reason = "Eligible. Almost at the line — ntfy when they should be open."
        eligible = True
    else:
        status, label = "waiting_to_sail", "In port — not moving"
        extra = f" {move_label}" if move_label else ""
        portbit = f" Next port: {next_port}." if next_port else ""
        note = (
            f"Eligible. Casino and shops closed. Once they leave, ~{eta_min:.0f} min via "
            f"{route_name or 'a water-only path'} to the estimated opening point.{extra}{portbit}"
        )
        eta_show = None
        eligibility = "eligible_docked"
        watch_reason = (
            "Eligible. ntfy when AIS shows they started moving, then ~15 min out, then tables should be open."
        )
        eligible = True

    if planned.notes:
        note = note + " " + " ".join(planned.notes)

    return _blank(
        **common,
        dist_to_land_nm=round(dist, 2),
        remaining_nm=round(remaining_show, 2),
        eta_min=None if eta_show is None else round(eta_show, 1),
        eta_after_sailaway_min=round(eta_min, 1),
        status=status,
        status_label=label,
        moving=moving,
        path_predicted=[[p[0], p[1]] for p in path_pts],
        crossing=list(planned.crossing) if planned.crossing else None,
        route_id=route_id,
        route_name=route_name,
        note=note,
        used_greedy=planned.used_greedy,
        channel_nm=round(planned.channel_nm, 2),
        sea_nm=round(planned.sea_nm, 2),
        eligibility=eligibility,
        eligible=eligible,
        watch_reason=watch_reason,
        move_eta_min=move_eta,
        move_eta_label=move_label,
        inbound=inbound,
        assume_channel_kt=speeds.channel_kt,
        assume_sea_kt=speeds.sea_kt,
        eta_local=_eta_clock(eta_show if eta_show is not None else eta_min, lon, lat, last=last_port),
        threshold_nm=model.threshold_nm,
        extras={"speed_model": how},
    )

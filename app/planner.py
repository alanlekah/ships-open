"""Snap to a known outbound fairway, else greedy water-only seaward path."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.geo import GEOD, LandIndex, dest_point, nm_between, path_nm
from app.port_routes import PORT_ROUTES, PortRoute

THRESHOLD_NM = 3.0
SNAP_NM = 3.0


@dataclass
class PlannedPath:
    route_id: str | None
    route_name: str | None
    remaining: list[tuple[float, float]]
    remaining_nm: float
    crossing: tuple[float, float] | None
    channel_nm: float
    sea_nm: float
    used_greedy: bool = False
    notes: list[str] = field(default_factory=list)
    inbound: bool | None = None
    berth_nm: float | None = None
    approach: list[tuple[float, float]] = field(default_factory=list)


def _nearest_vertex(coords, lat: float, lon: float) -> tuple[int, float]:
    best_i, best_d = 0, 1e9
    for i, c in enumerate(coords):
        d = nm_between((lat, lon), c)
        if d < best_d:
            best_i, best_d = i, d
    return best_i, best_d


def nearest_route(lat: float, lon: float) -> tuple[PortRoute | None, int, float]:
    best: tuple[PortRoute | None, int, float] = (None, 0, 1e9)
    for r in PORT_ROUTES:
        i, d = _nearest_vertex(r.coords, lat, lon)
        if d < best[2]:
            best = (r, i, d)
    return best


def heading_delta(a: float, b: float) -> float:
    d = abs(a - b) % 360.0
    return min(d, 360.0 - d)


def fairway_inbound(
    coords: tuple[tuple[float, float], ...] | list[tuple[float, float]],
    idx: int,
    lat: float,
    lon: float,
    cog: float | None,
) -> bool | None:
    """True if COG is toward the berth (opposite the stored seaward polyline)."""
    if cog is None or len(coords) < 2:
        return None
    nxt = min(idx + 1, len(coords) - 1)
    a = (lat, lon)
    b = coords[nxt]
    if nm_between(a, b) < 0.2:
        nxt = min(nxt + 1, len(coords) - 1)
        b = coords[nxt]
    if nm_between(a, b) < 0.05:
        if idx > 0:
            a, b = coords[idx - 1], coords[idx]
        else:
            a, b = coords[0], coords[1]
    az, _, _ = GEOD.inv(a[1], a[0], b[1], b[0])
    seaward = az % 360.0
    delta = heading_delta(cog, seaward)
    if delta > 100:
        return True
    if delta < 80:
        return False
    return None


def _back_along(coords, start_i: int, lat: float, lon: float) -> list[tuple[float, float]]:
    remaining = [(lat, lon)]
    for c in reversed(coords[: start_i + 1]):
        remaining.append(c)
    return remaining


def _forward_along(coords, start_i: int, lat: float, lon: float) -> list[tuple[float, float]]:
    """Remaining centerline from the ship, going seaward (higher index)."""
    remaining = [(lat, lon)]
    for c in coords[start_i + 1 :]:
        remaining.append(c)
    if len(remaining) == 1 and start_i + 1 < len(coords):
        remaining.append(coords[start_i + 1])
    return remaining


def past_open_boundary(
    lat: float,
    lon: float,
    land: LandIndex,
    route_id: str | None = None,
    threshold_nm: float = THRESHOLD_NM,
) -> bool:
    return land.dist_nm(lat, lon) >= threshold_nm


def clip_to_threshold(
    path: list[tuple[float, float]],
    land: LandIndex,
    threshold_nm: float = THRESHOLD_NM,
    route_id: str | None = None,
) -> tuple[list[tuple[float, float]], tuple[float, float] | None]:
    if not path:
        return [], None
    out = [path[0]]
    crossing = None
    prev_outside = past_open_boundary(*path[0], land, route_id, threshold_nm)
    if prev_outside:
        return [path[0]], path[0]
    for pt in path[1:]:
        outside = past_open_boundary(*pt, land, route_id, threshold_nm)
        if outside and not prev_outside:
            crossing = pt
            out.append(pt)
            break
        out.append(pt)
        prev_outside = outside
    else:
        last = path[-1]
        if past_open_boundary(*last, land, route_id, threshold_nm):
            crossing = last
    return out, crossing


def channel_split(path: list[tuple[float, float]], land: LandIndex) -> tuple[float, float]:
    """Until the 3 nm line this is still a harbor transit, not ocean speed."""
    if len(path) < 2:
        return 0.0, 0.0
    channel = 0.0
    sea = 0.0
    in_channel = True
    for i in range(len(path) - 1):
        seg = nm_between(path[i], path[i + 1])
        if in_channel and land.dist_nm(*path[i]) < 3.0:
            channel += seg
        else:
            in_channel = False
            sea += seg
    return channel, sea


def greedy_seaward(
    lat: float,
    lon: float,
    land: LandIndex,
    cog: float | None,
    threshold_nm: float = THRESHOLD_NM,
    step_nm: float = 0.45,
    max_steps: int = 90,
    route_id: str | None = None,
) -> list[tuple[float, float]]:
    heading = cog if cog is not None else 90.0
    path = [(lat, lon)]
    for _ in range(max_steps):
        if past_open_boundary(lat, lon, land, route_id, threshold_nm):
            break
        best = None
        for delta in range(-105, 106, 15):
            h = (heading + delta) % 360.0
            nlat, nlon = dest_point(lat, lon, h, step_nm)
            if land.is_land(nlat, nlon):
                continue
            dist = land.dist_nm(nlat, nlon)
            score = dist * 10.0 - abs(delta) * 0.03
            if best is None or score > best[0]:
                best = (score, nlat, nlon, h)
        if best is None:
            break
        _, lat, lon, heading = best
        path.append((lat, lon))
    return path


def plan_path(
    lat: float,
    lon: float,
    land: LandIndex,
    cog: float | None = None,
    prefer_route_id: str | None = None,
    threshold_nm: float = THRESHOLD_NM,
) -> PlannedPath:
    notes: list[str] = []
    chosen: PortRoute | None = None
    idx = 0
    snap_d = 1e9

    if prefer_route_id:
        for r in PORT_ROUTES:
            if r.id == prefer_route_id:
                idx, snap_d = _nearest_vertex(r.coords, lat, lon)
                if snap_d <= SNAP_NM:
                    chosen = r
                break

    if chosen is None:
        chosen, idx, snap_d = nearest_route(lat, lon)
        if chosen is None or snap_d > SNAP_NM:
            chosen = None

    if chosen is not None:
        inbound = fairway_inbound(chosen.coords, idx, lat, lon, cog)
        berth_nm = round(nm_between((lat, lon), chosen.coords[0]), 2)
        approach = _back_along(chosen.coords, idx, lat, lon)
        if snap_d > 1.0:
            notes.append(
                f"{snap_d:.1f} nm off {chosen.name} centerline — remaining is from the ship, not the join"
            )
            greedy = greedy_seaward(lat, lon, land, cog, threshold_nm, route_id=chosen.id)
            clipped, crossing = clip_to_threshold(greedy, land, threshold_nm, chosen.id)
            ch, sea = channel_split(clipped, land)
            return PlannedPath(
                chosen.id,
                chosen.name,
                clipped,
                path_nm(clipped),
                crossing,
                ch,
                sea,
                used_greedy=True,
                notes=notes,
                inbound=inbound,
                berth_nm=berth_nm,
                approach=approach,
            )
        raw = _forward_along(chosen.coords, idx, lat, lon)
        if len(raw) < 2:
            notes.append("at seaward end of stored fairway")
            greedy = greedy_seaward(lat, lon, land, cog, threshold_nm, route_id=chosen.id)
            clipped, crossing = clip_to_threshold(greedy, land, threshold_nm, chosen.id)
            ch, sea = channel_split(clipped, land)
            return PlannedPath(
                chosen.id,
                chosen.name,
                clipped,
                path_nm(clipped),
                crossing,
                ch,
                sea,
                used_greedy=True,
                notes=notes,
                inbound=inbound,
                berth_nm=berth_nm,
                approach=approach,
            )
        clipped, crossing = clip_to_threshold(raw, land, threshold_nm, chosen.id)
        if crossing is None:
            extra = greedy_seaward(
                *clipped[-1], land, cog, threshold_nm, route_id=chosen.id
            )
            clipped, crossing = clip_to_threshold(
                clipped[:-1] + extra, land, threshold_nm, chosen.id
            )
            notes.append("fairway extended with water-only path")
        ch, sea = channel_split(clipped, land)
        if snap_d > 0.4:
            notes.append(f"snapped {snap_d:.1f} nm onto {chosen.name}")
        return PlannedPath(
            chosen.id,
            chosen.name,
            clipped,
            path_nm(clipped),
            crossing,
            ch,
            sea,
            used_greedy=False,
            notes=notes,
            inbound=inbound,
            berth_nm=berth_nm,
            approach=approach,
        )

    greedy = greedy_seaward(lat, lon, land, cog, threshold_nm)
    clipped, crossing = clip_to_threshold(greedy, land, threshold_nm)
    ch, sea = channel_split(clipped, land)
    notes.append("no stored fairway nearby — water-only path")
    return PlannedPath(
        None,
        None,
        clipped,
        path_nm(clipped),
        crossing,
        ch,
        sea,
        used_greedy=True,
        notes=notes,
    )

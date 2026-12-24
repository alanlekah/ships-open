"""Named cruise ports. Berth/area coordinates — not fairway centerlines.

Itinerary text and AIS destinations resolve against this list so a new call
does not need a hand-drawn channel. Stored fairways still win when the ship
is actually on one.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from app.geo import nm_between

_PORTS_PATH = Path(__file__).resolve().parent.parent / "data" / "cruise_ports.json"
_SPLIT = re.compile(r"[,/;]| - ")


@dataclass(frozen=True)
class CruisePort:
    id: str
    name: str
    lat: float
    lon: float
    tz: str
    aliases: tuple[str, ...] = ()

    @property
    def point(self) -> tuple[float, float]:
        return (self.lat, self.lon)


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


@lru_cache(maxsize=1)
def all_ports() -> tuple[CruisePort, ...]:
    try:
        rows = json.loads(_PORTS_PATH.read_text())
    except (OSError, ValueError, TypeError):
        return ()
    out: list[CruisePort] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            port = CruisePort(
                id=str(row["id"]),
                name=str(row["name"]),
                lat=float(row["lat"]),
                lon=float(row["lon"]),
                tz=str(row.get("tz") or "America/New_York"),
                aliases=tuple(str(a) for a in (row.get("aliases") or []) if a),
            )
        except (KeyError, TypeError, ValueError):
            continue
        out.append(port)
    return tuple(out)


def coords_by_name() -> dict[str, tuple[float, float]]:
    return {port.name: port.point for port in all_ports()}


def _keys(port: CruisePort) -> tuple[str, ...]:
    names = (port.id, port.name, *port.aliases)
    return tuple(k for k in (_norm(n) for n in names) if k)


def find_port(text: str | None) -> CruisePort | None:
    """Match itinerary / AIS destination text to a known cruise port."""
    raw = (text or "").strip()
    if not raw:
        return None
    blob = _norm(raw)
    if not blob:
        return None
    ports = all_ports()
    for port in ports:
        if blob in _keys(port):
            return port
    padded = f" {blob} "
    best: CruisePort | None = None
    best_len = 0
    for port in ports:
        for key in _keys(port):
            if len(key) < 4:
                continue
            if f" {key} " in padded and len(key) > best_len:
                best, best_len = port, len(key)
    if best:
        return best
    head = _norm(_SPLIT.split(raw, maxsplit=1)[0])
    if head and head != blob:
        for port in ports:
            if head in _keys(port):
                return port
    return None


def nearest_port(lat: float | None, lon: float | None, max_nm: float = 40.0) -> CruisePort | None:
    if lat is None or lon is None:
        return None
    best: CruisePort | None = None
    best_d = max_nm
    for port in all_ports():
        d = nm_between((lat, lon), port.point)
        if d <= best_d:
            best, best_d = port, d
    return best


def clock_zone(
    lat: float | None,
    lon: float | None,
    last: CruisePort | None = None,
) -> str:
    if last and lat is not None and lon is not None:
        if nm_between((lat, lon), last.point) <= 250.0:
            return last.tz
    elif last:
        return last.tz
    near = nearest_port(lat, lon, max_nm=30.0)
    if near:
        return near.tz
    if lon is None:
        return "America/New_York"
    if lat is not None and lat >= 44.3 and -67.0 <= lon <= -52.0:
        return "America/Halifax"
    if lon < -115:
        return "America/Los_Angeles"
    if lon < -102:
        return "America/Denver"
    if lon < -90:
        return "America/Chicago"
    return "America/New_York"

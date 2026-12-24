"""Typical outbound fairways.

Ships cannot drive through land. These polylines follow the real exit channel
from the berth to open water. Remaining distance is measured along the route,
then clipped at the globally learned opening-distance estimate.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PortRoute:
    id: str
    name: str
    coords: tuple[tuple[float, float], ...]  # (lat, lon) berth → sea


# Coordinates are approximate fairway centerlines, not official ENC tracks.
PORT_ROUTES: tuple[PortRoute, ...] = (
    PortRoute(
        "miami",
        "Miami · Government Cut",
        (
            (25.7788, -80.1785),
            (25.7760, -80.1680),
            (25.7725, -80.1540),
            (25.7688, -80.1400),
            (25.7650, -80.1260),
            (25.7632, -80.1120),
            (25.7620, -80.1000),
            (25.7610, -80.0880),
            (25.7590, -80.0720),
            (25.7540, -80.0520),
            (25.7460, -80.0280),
            (25.7360, -79.9920),
            (25.7220, -79.9400),
            (25.7000, -79.8700),
            (25.6700, -79.8000),
            (25.6300, -79.7200),
        ),
    ),
    PortRoute(
        "everglades",
        "Port Everglades · Fort Lauderdale",
        (
            (26.0940, -80.1230),
            (26.0930, -80.1120),
            (26.0945, -80.1055),
            (26.0930, -80.0920),
            (26.0900, -80.0700),
            (26.0860, -80.0400),
            (26.0780, -79.9900),
            (26.0650, -79.9200),
            (26.0450, -79.8400),
        ),
    ),
    PortRoute(
        "canaveral",
        "Port Canaveral",
        (
            (28.4110, -80.6080),
            (28.4075, -80.5900),
            (28.4055, -80.5680),
            (28.4045, -80.5430),
            (28.4020, -80.5200),
            (28.3960, -80.4800),
            (28.3850, -80.4300),
            (28.3650, -80.3600),
            (28.3400, -80.2800),
        ),
    ),
    PortRoute(
        "tampa",
        "Tampa · Egmont Channel",
        (
            (27.9420, -82.4460),
            (27.9300, -82.4450),
            (27.9050, -82.4520),
            (27.8700, -82.4550),
            (27.8300, -82.4600),
            (27.7800, -82.4950),
            (27.7200, -82.5400),
            (27.6500, -82.5900),
            (27.6000, -82.6200),
            (27.5750, -82.7000),
            (27.5550, -82.8000),
            (27.5350, -82.9200),
            (27.5100, -83.0500),
        ),
    ),
    PortRoute(
        "galveston",
        "Galveston",
        (
            (29.3090, -94.7930),
            (29.3160, -94.7700),
            (29.3280, -94.7380),
            (29.3360, -94.7000),
            (29.3430, -94.6400),
            (29.3520, -94.5600),
            (29.3600, -94.4600),
        ),
    ),
    PortRoute(
        "new_orleans",
        "New Orleans · Mississippi River",
        (
            (29.9340, -90.0610),
            (29.9180, -90.0720),
            (29.8980, -90.0880),
            (29.8780, -90.0480),
            (29.8480, -89.9780),
            (29.7800, -89.9580),
            (29.6800, -89.9680),
            (29.5700, -89.8480),
            (29.4500, -89.6500),
            (29.3200, -89.4500),
            (29.1800, -89.2550),
            (29.0800, -89.2550),
            (28.9800, -89.4000),
            (28.9000, -89.5000),
        ),
    ),
    PortRoute(
        "cape_liberty",
        "Cape Liberty · Ambrose Channel",
        (
            (40.6675, -74.0730),
            (40.6580, -74.0550),
            (40.6430, -74.0400),
            (40.6200, -74.0420),
            (40.5900, -74.0450),
            (40.5500, -74.0400),
            (40.5100, -73.9850),
            (40.4700, -73.9200),
            (40.4300, -73.8300),
            (40.3900, -73.7200),
            (40.3500, -73.6000),
        ),
    ),
    PortRoute(
        "brooklyn",
        "Brooklyn · Narrows / Ambrose",
        (
            (40.6840, -74.0150),
            (40.6600, -74.0250),
            (40.6200, -74.0420),
            (40.5900, -74.0450),
            (40.5500, -74.0400),
            (40.5100, -73.9850),
            (40.4700, -73.9200),
            (40.4300, -73.8300),
            (40.3900, -73.7200),
        ),
    ),
    PortRoute(
        "manhattan",
        "Manhattan · Hudson / Ambrose",
        (
            (40.7678, -74.0025),
            (40.7500, -74.0110),
            (40.7200, -74.0220),
            (40.7000, -74.0280),
            (40.6800, -74.0300),
            (40.6500, -74.0400),
            (40.6200, -74.0420),
            (40.5500, -74.0400),
            (40.5100, -73.9850),
            (40.4700, -73.9200),
            (40.4300, -73.8300),
            (40.3900, -73.7200),
        ),
    ),
    PortRoute(
        "san_juan",
        "San Juan · El Morro",
        (
            (18.4580, -66.1100),  # Old San Juan piers
            (18.4600, -66.1180),
            (18.4640, -66.1270),  # harbor mouth, El Morro / Isla de Cabras
            (18.4720, -66.1300),
            (18.4850, -66.1295),
            (18.5000, -66.1280),
            (18.5200, -66.1250),
            (18.5500, -66.1200),
            (18.6000, -66.1100),
        ),
    ),
    PortRoute(
        "nassau",
        "Nassau",
        # Prince George Wharf, west along the harbor, out the western entrance
        # and NNW. Traced from a real arrival; ships
        # leave the same way. The old line ran east across Paradise Island.
        (
            (25.0825, -77.3405),  # Prince George Wharf
            (25.0838, -77.3440),
            (25.0845, -77.3480),
            (25.0865, -77.3530),  # western harbor entrance
            (25.0890, -77.3552),
            (25.1020, -77.3614),
            (25.1213, -77.3733),
            (25.1433, -77.3873),
            (25.1722, -77.4069),
            (25.1927, -77.4211),
            (25.2177, -77.4357),
        ),
    ),
    PortRoute(
        "barcelona",
        "Barcelona",
        (
            (41.3530, 2.1650),
            (41.3420, 2.1720),
            (41.3220, 2.1880),
            (41.3000, 2.2100),
            (41.2680, 2.2450),
            (41.2300, 2.2900),
        ),
    ),
    PortRoute(
        "civitavecchia",
        "Civitavecchia",
        (
            (42.0930, 11.7900),
            (42.1000, 11.8120),
            (42.1120, 11.8600),
            (42.1250, 11.9300),
            (42.1400, 12.0200),
        ),
    ),
    PortRoute(
        "southampton",
        "Southampton · Solent",
        (
            (50.8965, -1.4040),
            (50.8880, -1.3900),
            (50.8500, -1.3300),
            (50.8000, -1.2950),
            (50.7400, -1.2400),
            (50.6800, -1.0900),
            (50.6500, -0.9400),
            (50.6200, -0.7800),
        ),
    ),
    PortRoute(
        "boston",
        "Boston · Reserved Channel",
        (
            (42.3435, -71.0342),  # Flynn Cruiseport / Black Falcon
            (42.3428, -71.0250),
            (42.3426, -71.0150),
            (42.3440, -71.0050),
            (42.3400, -70.9950),
            (42.3340, -70.9800),
            (42.3330, -70.9600),
            (42.3380, -70.9400),
            (42.3500, -70.9200),
            (42.3650, -70.8900),
            (42.3800, -70.8500),
            (42.4000, -70.8000),
            (42.4062, -70.7538),
            (42.4135, -70.7169),  # observed casino and shops opening
            (42.4202, -70.6831),
            (42.4600, -70.6500),
            (42.4750, -70.6200),
            (42.4900, -70.5900),
        ),
    ),
    PortRoute(
        "saint_john",
        "Saint John · Bay of Fundy",
        (
            (45.2690, -66.0630),
            (45.2524, -66.0609),
            (45.2358, -66.0589),
            (45.2192, -66.0568),
            (45.2026, -66.0548),
            (45.1860, -66.0527),
            (45.1694, -66.0507),
            (45.1528, -66.0486),
            (45.1362, -66.0466),
            (45.1196, -66.0445),
            (45.1030, -66.0425),
            (45.0864, -66.0404),
            (45.0698, -66.0384),
            (45.0532, -66.0363),
            (45.0366, -66.0343),
            (45.0200, -66.0322),
            (45.0034, -66.0302),
            (44.9868, -66.0281),
            (44.9702, -66.0261),
            (44.9536, -66.0240),
        ),
    ),
    PortRoute(
        "seattle",
        "Seattle · Puget Sound (often stays inside 12 nm)",
        (
            (47.6095, -122.3500),
            (47.6400, -122.4100),
            (47.7200, -122.4800),
            (47.8600, -122.4800),
            (48.1000, -122.7300),
            (48.2500, -122.8800),
            (48.4200, -122.9200),
            (48.5000, -123.1500),
            (48.4500, -123.4000),
            (48.4000, -123.7000),
            (48.4500, -124.2000),
            (48.5000, -124.7000),
        ),
    ),
)


def routes_public() -> list[dict]:
    return [{"id": r.id, "name": r.name} for r in PORT_ROUTES]


def route_by_id(route_id: str) -> PortRoute | None:
    for r in PORT_ROUTES:
        if r.id == route_id:
            return r
    return None


_DEST_KEYS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("miami", ("miami", "usmia", "government cut")),
    ("everglades", ("everglades", "lauderdale", "uspef", "fll")),
    ("canaveral", ("canaveral", "orlando", "uspcv")),
    ("tampa", ("tampa", "ustpa")),
    ("galveston", ("galveston", "usgls")),
    ("new_orleans", ("orleans", "usmsy", "nola")),
    ("cape_liberty", ("cape liberty", "bayonne", "usnwk", "liberty")),
    ("brooklyn", ("brooklyn", "red hook")),
    ("manhattan", ("manhattan", "pier 88", "pier 90", "pier 92", "hudson")),
    ("san_juan", ("san juan", "ussju", "puerto rico")),
    ("nassau", ("nassau", "bahamas")),
    ("barcelona", ("barcelona", "esbcn")),
    ("civitavecchia", ("civitavecchia", "rome", "itciv")),
    ("southampton", ("southampton", "gbsou", "solent")),
    ("boston", ("boston", "usbos", "black falcon", "flynn")),
    ("saint_john", ("saint john", "st john", "casjb")),
    ("seattle", ("seattle", "ussea", "puget")),
)

_NYC_IDS = ("manhattan", "brooklyn", "cape_liberty")
_NYC_WORDS = ("new york", "usnyc", " nyc", "nyc ", "newyork")


def _nearest_of(ids: tuple[str, ...], lat: float | None, lon: float | None) -> str:
    from app.geo import nm_between

    if lat is None or lon is None:
        return ids[0]
    best_id, best_d = ids[0], 1e9
    for rid in ids:
        r = route_by_id(rid)
        if not r:
            continue
        d = nm_between((lat, lon), r.coords[0])
        if d < best_d:
            best_id, best_d = rid, d
    return best_id


def near_route(lat: float | None, lon: float | None, route_id: str | None, max_nm: float = 3.0) -> bool:
    """True when the ship is on/near that fairway — not merely bound there next."""
    from app.geo import nm_between

    r = route_by_id(route_id or "")
    if not r or lat is None or lon is None:
        return False
    return min(nm_between((lat, lon), c) for c in r.coords) <= max_nm


def route_from_text(dest: str | None, lat: float | None = None, lon: float | None = None) -> str | None:
    """Map a public AIS destination to a stored fairway."""
    d = " " + (dest or "").lower().replace(".", " ") + " "
    for rid, keys in _DEST_KEYS:
        if any(k in d for k in keys):
            return rid
    if any(k in d for k in _NYC_WORDS):
        return _nearest_of(_NYC_IDS, lat, lon)
    return None


def same_harbor(a: str | None, b: str | None) -> bool:
    if not a or not b:
        return False
    if a == b:
        return True
    nyc = set(_NYC_IDS)
    return a in nyc and b in nyc

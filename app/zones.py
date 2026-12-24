"""Places where the 3 nm gambling line is the wrong story."""

from __future__ import annotations

from dataclasses import dataclass

from pyproj import Geod

GEOD = Geod(ellps="WGS84")


@dataclass(frozen=True)
class Zone:
    id: str
    name: str
    lat: float
    lon: float
    radius_nm: float
    kind: str  # open_in_port | no_casino


ZONES: tuple[Zone, ...] = (
    Zone("cococay", "Perfect Day at CocoCay", 25.8240, -77.9360, 2.5, "open_in_port"),
    Zone("labadee", "Labadee", 19.7860, -72.2480, 2.5, "open_in_port"),
    Zone("castaway", "Castaway Cay", 26.0835, -77.5330, 2.0, "open_in_port"),
    Zone("harvest", "Harvest Caye", 16.2100, -88.3950, 2.0, "open_in_port"),
    Zone("princess_cays", "Princess Cays", 22.0780, -74.2190, 2.0, "open_in_port"),
    Zone("ocean_cay", "Ocean Cay", 25.4200, -79.2070, 2.0, "open_in_port"),
)


def zone_at(lat: float, lon: float) -> Zone | None:
    for z in ZONES:
        _, _, m = GEOD.inv(lon, lat, z.lon, z.lat)
        if m / 1852.0 <= z.radius_nm:
            return z
    return None

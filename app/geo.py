"""Distance-to-land using Natural Earth polygons + geodesic length."""

from __future__ import annotations

import json
from pathlib import Path

from pyproj import Geod
from shapely.geometry import MultiPolygon, Point, Polygon, box, shape
from shapely.ops import nearest_points, unary_union
from shapely.strtree import STRtree

GEOD = Geod(ellps="WGS84")
NM = 1852.0
DEFAULT_LAND = Path(__file__).resolve().parent.parent / "data" / "ne_50m_land.geojson"
# 10m coast around cruise ports. 50m has no Miami Beach or Bimini, and fills
# Road Town harbour. Inside its boxes it replaces 50m.
COAST_DETAIL = Path(__file__).resolve().parent.parent / "data" / "coast_detail.geojson"


def _polygons(collection: dict) -> list:
    out = []
    for feat in collection["features"]:
        g = shape(feat["geometry"])
        if isinstance(g, (Polygon, MultiPolygon)):
            out.append(g)
    return out


class LandIndex:
    def __init__(self, geoms: list):
        self.geoms = [g for g in geoms if g and not g.is_empty]
        self.tree = STRtree(self.geoms)

    @classmethod
    def from_geojson(cls, path: Path | None = None) -> "LandIndex":
        geoms = _polygons(json.loads((path or DEFAULT_LAND).read_text()))
        if path or not COAST_DETAIL.exists():
            return cls(geoms)
        detail = json.loads(COAST_DETAIL.read_text())
        cut = unary_union([box(*b) for b in detail.get("regions") or []])
        geoms = [g.difference(cut) if g.intersects(cut) else g for g in geoms]
        return cls(geoms + _polygons(detail))

    @classmethod
    def from_polygons(cls, polygons: list[Polygon]) -> "LandIndex":
        return cls(polygons)

    def dist_nm(self, lat: float, lon: float, search_deg: float = 0.7) -> float:
        p = Point(lon, lat)
        idxs = self.tree.query(p.buffer(search_deg))
        if len(idxs) == 0:
            if search_deg < 4.0:
                return self.dist_nm(lat, lon, search_deg=4.0)
            return 999.0
        best = 999.0
        for i in idxs:
            geom = self.geoms[int(i)]
            if geom.contains(p):
                return 0.0
            _a, b = nearest_points(p, geom)
            _, _, meters = GEOD.inv(p.x, p.y, b.x, b.y)
            best = min(best, meters / NM)
        return best

    def is_land(self, lat: float, lon: float) -> bool:
        return self.dist_nm(lat, lon, search_deg=0.15) == 0.0


def dest_point(lat: float, lon: float, az: float, nm: float) -> tuple[float, float]:
    nlon, nlat, _ = GEOD.fwd(lon, lat, az, nm * NM)
    return nlat, nlon


def nm_between(a: tuple[float, float], b: tuple[float, float]) -> float:
    _, _, meters = GEOD.inv(a[1], a[0], b[1], b[0])
    return meters / NM


def path_nm(coords: list[tuple[float, float]]) -> float:
    if len(coords) < 2:
        return 0.0
    return sum(nm_between(coords[i], coords[i + 1]) for i in range(len(coords) - 1))


def bearing(a: tuple[float, float], b: tuple[float, float]) -> float:
    az, _, _ = GEOD.inv(a[1], a[0], b[1], b[0])
    return (az + 360.0) % 360.0


# Keep a module-level index so FastAPI workers share one load.
_LAND: LandIndex | None = None


def land_index() -> LandIndex:
    global _LAND
    if _LAND is None:
        _LAND = LandIndex.from_geojson()
    return _LAND


def set_land_index(idx: LandIndex | None) -> None:
    global _LAND
    _LAND = idx

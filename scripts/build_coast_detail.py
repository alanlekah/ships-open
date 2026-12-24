"""Cut Natural Earth 10m land down to the harbors the 50m layer gets wrong.

ne_50m has no Miami Beach, Fisher Island or Key Biscayne, so Government Cut
measured 3.5 nm from land and Miami "opened" inside the jetties. It has no
Bimini at all, and it fills Road Town harbour (Tortola) with land.

Every catalog port gets a box of 10m coast, plus the longer harbor approaches
below. Inside those boxes 10m replaces 50m. Ports with an observed opening
distance in opening_calibrations.json stay on 50m: that distance was measured
against it.

    pip install pyshp shapely
    python scripts/build_coast_detail.py ne_10m_land.shp ne_10m_minor_islands.shp
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import shapefile
from shapely.geometry import box, mapping, shape
from shapely.ops import unary_union

DATA = Path(__file__).resolve().parent.parent / "data"
OUT = DATA / "coast_detail.geojson"
PORT_BOX_DEG = 0.3

# (name, west, south, east, north)
REGIONS = (
    ("miami", -80.45, 25.45, -79.90, 26.00),
    ("new_york", -74.35, 40.30, -73.55, 40.90),
    ("san_juan", -66.30, 18.35, -65.70, 18.65),
    ("galveston", -95.10, 29.10, -94.30, 29.60),
    ("tampa", -83.20, 27.35, -82.30, 28.10),
    ("barcelona", 1.95, 41.15, 2.45, 41.50),
)


def _boxes() -> list[tuple[float, float, float, float]]:
    calibrated = {
        row.get("route_id")
        for row in json.loads((DATA / "opening_calibrations.json").read_text())
    }
    out = [(w, s, e, n) for _name, w, s, e, n in REGIONS]
    for port in json.loads((DATA / "cruise_ports.json").read_text()):
        if port["id"] in calibrated:
            continue
        lat, lon, d = port["lat"], port["lon"], PORT_BOX_DEG
        out.append((lon - d, lat - d, lon + d, lat + d))
    return [tuple(round(v, 4) for v in b) for b in out]


def main(paths: list[str]) -> None:
    boxes = _boxes()
    cut = unary_union([box(*b) for b in boxes])
    features = []
    for path in paths:
        for shp in shapefile.Reader(path).shapes():
            geom = shape(shp.__geo_interface__)
            if not geom.intersects(cut):
                continue
            piece = geom.intersection(cut)
            for part in getattr(piece, "geoms", [piece]):
                if part.is_empty or part.geom_type != "Polygon":
                    continue
                features.append(
                    {"type": "Feature", "properties": {}, "geometry": mapping(part)}
                )
    OUT.write_text(
        json.dumps({"type": "FeatureCollection", "regions": boxes, "features": features})
    )
    print(f"wrote {len(features)} pieces in {len(boxes)} boxes to {OUT}")


if __name__ == "__main__":
    main(sys.argv[1:])

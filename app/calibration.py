"""Empirical opening boundaries learned from observed sailaways."""

from __future__ import annotations

import json
import statistics
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

_CALIBRATIONS = (
    Path(__file__).resolve().parent.parent / "data" / "opening_calibrations.json"
)


@dataclass(frozen=True)
class OpeningModel:
    threshold_nm: float
    transit_speed_kt: float
    staff_lag_min: float
    samples: int


@lru_cache(maxsize=1)
def observations() -> list[dict]:
    try:
        rows = json.loads(_CALIBRATIONS.read_text())
    except (OSError, ValueError, TypeError):
        return []
    return [row for row in rows if isinstance(row, dict)]


def _median(rows: list[dict], key: str, fallback: float) -> float:
    values = []
    for row in rows:
        try:
            values.append(float(row[key]))
        except (KeyError, TypeError, ValueError):
            continue
    return statistics.median(values) if values else fallback


@lru_cache(maxsize=16)
def opening_model(route_id: str | None = None) -> OpeningModel:
    """Per-route model when we have a local observation.

    Unknown harbors use the 3 nm planner default — not Boston's 9.53 nm line.
    """
    rows = observations()
    if route_id:
        local = [row for row in rows if row.get("route_id") == route_id]
        if local:
            rows = local
        elif route_id not in (None, "", "boston"):
            return OpeningModel(
                threshold_nm=3.0,
                transit_speed_kt=12.0,
                staff_lag_min=5.0,
                samples=0,
            )
        else:
            rows = [row for row in rows if row.get("route_id") in (None, "", "boston")] or rows
    else:
        rows = [row for row in rows if row.get("route_id") in (None, "", "boston")] or rows
    return OpeningModel(
        threshold_nm=max(3.0, min(12.0, _median(rows, "dist_to_land_nm", 3.0))),
        transit_speed_kt=max(
            6.0, min(18.0, _median(rows, "avg_transit_speed_kt", 12.0))
        ),
        staff_lag_min=max(0.0, min(30.0, _median(rows, "staff_lag_min", 5.0))),
        samples=len(rows),
    )

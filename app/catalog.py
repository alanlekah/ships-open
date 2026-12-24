"""Cruise ships that actually have a casino. Any 9-digit MMSI still works from the box."""

from __future__ import annotations

import json
from pathlib import Path

_SHIPS_PATH = Path(__file__).resolve().parent.parent / "data" / "ships.json"
SHIPS: list[dict] = json.loads(_SHIPS_PATH.read_text())

_LINE_RANK = {
    "Virgin Voyages": 0,
    "Celebrity": 1,
    "Royal Caribbean": 2,
    "Disney": 3,
    "Carnival": 4,
    "MSC": 5,
}


def all_ships() -> list[dict]:
    return sorted(SHIPS, key=lambda s: (_LINE_RANK.get(s["line"], 50), s["name"]))


def search_ships(q: str) -> list[dict]:
    q = (q or "").strip().lower()
    pool = all_ships()
    if not q:
        return pool
    out = [s for s in pool if q in f"{s['name']} {s['mmsi']} {s['line']} {s.get('imo','')}".lower()]
    if q.isdigit() and len(q) == 9 and not any(s["mmsi"] == q for s in out):
        out.insert(0, {"name": f"MMSI {q}", "mmsi": q, "imo": "", "line": "Custom"})
    return out


def ship_by_mmsi(mmsi: str) -> dict:
    mmsi = str(mmsi).strip()
    for s in SHIPS:
        if s["mmsi"] == mmsi:
            return s
    return {"name": f"MMSI {mmsi}", "mmsi": mmsi, "imo": "", "line": "Custom"}


# Client-side keep-list. The bbox stream is not filtered by MMSI upstream.
# Large enough for the named fleet plus a few watched customs.
AIS_MMSI_LIMIT = 80


def all_mmsis() -> list[str]:
    out: list[str] = []
    for s in all_ships():
        m = str(s.get("mmsi") or "").strip()
        if m and m not in out:
            out.append(m)
    return out[:AIS_MMSI_LIMIT]

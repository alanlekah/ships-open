"""Ships Open HTTP API + static map."""

from __future__ import annotations

import asyncio
import logging
import re
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import guard
from app.ais import AisClient
from app.catalog import AIS_MMSI_LIMIT, all_mmsis, all_ships, search_ships, ship_by_mmsi
from app.geo import land_index
from app.ntfy import normalize_server, normalize_topic, publish
from app.port_routes import route_by_id, routes_public
from app.store import Store, TopicTaken, default_db
from app.worker import hot_mmsis, prediction_for, tick, touch

# Ships outside the catalog cost live AIS slots.
# This many can be looked up at once; the catalog is always open.
CUSTOM_HOT_MAX = 10
MMSI_RE = re.compile(r"^\d{9}$")
CATALOG = {str(s["mmsi"]).strip() for s in all_ships()}

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger("shipsopen")

STATIC = Path(__file__).resolve().parent / "static"
DB_PATH = default_db()


class WatchIn(BaseModel):
    mmsi: str = Field(min_length=5, max_length=16)
    topic: str
    server: str | None = None
    route_id: str | None = None


class AssumeIn(BaseModel):
    mmsi: str
    route_id: str | None = None


class TestIn(BaseModel):
    topic: str
    server: str | None = None


def _store() -> Store:
    return app.state.store


def desired_mmsis(store: Store, *extra: str) -> list[str]:
    out: list[str] = []
    for m in list(extra) + store.watched_mmsis() + hot_mmsis() + all_mmsis():
        m = str(m).strip()
        if m and m not in out:
            out.append(m)
    return out[:AIS_MMSI_LIMIT]


def _follow(mmsi: str) -> None:
    touch(mmsi)
    app.state.ais.set_mmsis(desired_mmsis(_store(), mmsi))


def _on_fix(
    mmsi: str,
    lat: float,
    lon: float,
    sog: float | None,
    cog: float | None,
    nav_status: int | None = None,
) -> None:
    app.state.store.set_position(mmsi, lat, lon, sog, cog, "ais", nav_status=nav_status)


def _on_destination(mmsi: str, destination: str) -> None:
    app.state.store.set_destination(mmsi, destination)


@asynccontextmanager
async def lifespan(app: FastAPI):
    store = Store(DB_PATH)
    app.state.store = store
    app.state.land = land_index()
    ais = AisClient(_on_fix, on_destination=_on_destination)
    app.state.ais = ais
    ais.set_mmsis(desired_mmsis(store))

    async def loop():
        ais_task = asyncio.create_task(ais.run_forever(), name="ais")
        try:
            while True:
                ais.set_mmsis(desired_mmsis(store))
                try:
                    await asyncio.to_thread(tick, store, app.state.land)
                except Exception as exc:
                    log.warning("tick failed: %s", exc)
                await asyncio.sleep(5)
        finally:
            ais_task.cancel()

    task = asyncio.create_task(loop(), name="tick")
    log.info("shipsopen up ais_key=%s", "yes" if ais.api_key else "no")
    yield
    task.cancel()


# No public API docs: the site is open, the schema does not need to be.
app = FastAPI(title="Ships Open", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/health")
def health():
    ais: AisClient = app.state.ais
    return {
        "ok": True,
        "ais": ais.status,
        "ais_error": "" if ais.status == "live" else ais.last_error,
        "has_key": bool(ais.api_key),
        "watches": len(app.state.store.watches()),
        "following": ais.mmsis[:20],
        "following_n": len(ais.mmsis),
        "ais_fixes": ais.fix_count,
        "ais_msgs": ais.msg_count,
        "ais_last": ais.last_fix_mmsi,
        "ais_type": ais.last_msg_type,
        "cached": app.state.store.position_count(),
    }


@app.get("/api/ships")
def ships(q: str = ""):
    return search_ships(q)


@app.get("/api/routes")
def routes():
    return routes_public()


def _check_mmsi(mmsi: str) -> str:
    """A catalog ship, or a custom 9-digit MMSI while there is room for one more."""
    mmsi = (mmsi or "").strip()
    if mmsi in CATALOG:
        return mmsi
    if not MMSI_RE.match(mmsi):
        raise HTTPException(400, "MMSI must be 9 digits")
    hot = set(hot_mmsis()) | set(_store().watched_mmsis())
    if mmsi not in hot and len(hot - CATALOG) >= CUSTOM_HOT_MAX:
        raise HTTPException(503, "Too many custom ships are being looked up right now. Pick one from the list.")
    return mmsi


@app.get("/api/state/{mmsi}")
def state(mmsi: str):
    mmsi = _check_mmsi(mmsi)
    _follow(mmsi)
    store = _store()
    pred = prediction_for(store, app.state.land, mmsi)
    trail = store.trail(mmsi)
    pos = store.position(mmsi)
    return {
        **pred.public(),
        "trail": trail,
        "ais_source": None if not pos else pos.get("source"),
        "ship": ship_by_mmsi(mmsi),
    }


@app.post("/api/assume")
def assume(body: AssumeIn, x_admin_token: str | None = Header(default=None)):
    # The assumed route changes the prediction for everyone on that ship.
    if not guard.admin_ok(x_admin_token):
        raise HTTPException(403, "admin only")
    if body.route_id and not route_by_id(body.route_id):
        raise HTTPException(400, "unknown route")
    _store().set_assumed(body.mmsi.strip(), body.route_id)
    _follow(body.mmsi.strip())
    return {"ok": True}


@app.get("/api/watches")
def watches(owner: str | None = Depends(guard.optional_owner)):
    # No id yet means a new browser: it has no watches.
    if owner is None:
        return []
    out = []
    for w in _store().watches(owner):
        out.append({**w, "ship": ship_by_mmsi(w["mmsi"])})
    return out


@app.post("/api/watches")
def add_watch(body: WatchIn, owner: str = Depends(guard.require_owner)):
    try:
        topic = normalize_topic(body.topic)
        server = normalize_server(body.server)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    mmsi = _check_mmsi(body.mmsi)
    if body.route_id and not route_by_id(body.route_id):
        raise HTTPException(400, "unknown route")
    store = _store()
    # The page re-saves its watch on every load; only new ones count against the caps.
    if not store.has_watch(owner, mmsi, topic, server):
        guard.check([
            (f"watch:{owner}", 20, 3600),
            ("watch:all", 120, 3600),
        ])
        mine = store.watches(owner)
        replacing = any(w["topic"] == topic and w["server"] == server for w in mine)
        if not replacing and len(mine) >= guard.MAX_WATCHES_PER_OWNER:
            raise HTTPException(
                409, f"You can follow {guard.MAX_WATCHES_PER_OWNER} ships at a time. Drop one first."
            )
        if not replacing and store.watch_count() >= guard.MAX_WATCHES_TOTAL:
            raise HTTPException(503, "Ships Open is full right now. Try again later.")
    # One ship per topic: tracking a new ship replaces the old one.
    try:
        watch, removed = store.track_only(mmsi, topic, server, body.route_id, owner=owner)
    except TopicTaken as exc:
        raise HTTPException(
            409, "That ntfy topic is already used by someone else. Pick a different topic."
        ) from exc
    log.info("watch replace mmsi=%s removed=[%s]", mmsi, ",".join(removed))
    _follow(mmsi)
    return {"watch": watch, "ship": ship_by_mmsi(mmsi), "removed": removed}


@app.delete("/api/watches/ship/{mmsi}")
def drop_ship_watches(mmsi: str, owner: str = Depends(guard.require_owner)):
    _store().delete_watches_for(mmsi.strip(), owner=owner)
    return {"ok": True}


@app.delete("/api/watches/{watch_id}")
def drop_watch(watch_id: int, owner: str = Depends(guard.require_owner)):
    if not _store().delete_watch(watch_id, owner=owner):
        raise HTTPException(404, "no such watch")
    return {"ok": True}


@app.post("/api/ntfy-test")
def ntfy_test(body: TestIn, owner: str = Depends(guard.require_owner)):
    try:
        topic = normalize_topic(body.topic)
        server = normalize_server(body.server)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    # Every push leaves from this server's address, so strangers must not be able to send many.
    guard.check([
        (f"test:{owner}", 3, 600),
        (f"test-topic:{topic}", 3, 600),
        ("test:all", 30, 3600),
    ])
    try:
        publish(topic, "Ships Open test", "If you see this, your alerts are set up.", server=server, priority=3, tags="white_check_mark")
    except Exception as exc:
        raise HTTPException(502, f"ntfy failed: {exc}") from exc
    return {"ok": True}


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")

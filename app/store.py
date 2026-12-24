"""SQLite for watches, last fixes, and alert de-dupe."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from pathlib import Path


def default_db() -> Path:
    env = os.environ.get("SHIPSOPEN_DB")
    if env:
        return Path(env)
    if Path("/data").is_dir() and os.access("/data", os.W_OK):
        return Path("/data/shipsopen.db")
    return Path(__file__).resolve().parent.parent / "data" / "shipsopen.db"


DEFAULT_DB = default_db()

_lock = threading.RLock()


class TopicTaken(Exception):
    """The ntfy topic already belongs to another browser's watches."""


def connect(path: Path | None = None) -> sqlite3.Connection:
    p = path or DEFAULT_DB
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(p, check_same_thread=False, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS watches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            mmsi TEXT NOT NULL,
            topic TEXT NOT NULL,
            server TEXT NOT NULL,
            route_id TEXT,
            created_at REAL NOT NULL,
            UNIQUE(mmsi, topic, server)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS positions (
            mmsi TEXT PRIMARY KEY,
            lat REAL,
            lon REAL,
            sog REAL,
            cog REAL,
            ts REAL,
            source TEXT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS breadcrumbs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            mmsi TEXT NOT NULL,
            lat REAL NOT NULL,
            lon REAL NOT NULL,
            ts REAL NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS alerts (
            watch_id INTEGER NOT NULL,
            last_status TEXT,
            last_tag TEXT,
            last_at REAL,
            PRIMARY KEY (watch_id)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS assumed (
            mmsi TEXT PRIMARY KEY,
            route_id TEXT NOT NULL
        )
        """
    )
    cols = {r[1] for r in conn.execute("PRAGMA table_info(positions)")}
    if "nav_status" not in cols:
        conn.execute("ALTER TABLE positions ADD COLUMN nav_status INTEGER")
    if "destination" not in cols:
        conn.execute("ALTER TABLE positions ADD COLUMN destination TEXT")
    watch_cols = {r[1] for r in conn.execute("PRAGMA table_info(watches)")}
    if "owner" not in watch_cols:
        # Each browser's anonymous id owns its watches.
        # Rows from before have no owner until that browser saves them again.
        conn.execute("ALTER TABLE watches ADD COLUMN owner TEXT")
    conn.execute("CREATE INDEX IF NOT EXISTS watches_owner ON watches(owner)")
    alert_cols = {r[1] for r in conn.execute("PRAGMA table_info(alerts)")}
    if "last_eta" not in alert_cols:
        conn.execute("ALTER TABLE alerts ADD COLUMN last_eta REAL")
    if "sent_log" not in alert_cols:
        conn.execute("ALTER TABLE alerts ADD COLUMN sent_log TEXT")
    conn.commit()
    return conn


class Store:
    def __init__(self, path: Path | None = None):
        self.conn = connect(path)

    def add_watch(self, mmsi: str, topic: str, server: str, route_id: str | None) -> dict:
        with _lock:
            self.conn.execute(
                """
                INSERT INTO watches (mmsi, topic, server, route_id, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(mmsi, topic, server) DO UPDATE SET route_id=excluded.route_id
                """,
                (mmsi, topic, server, route_id, time.time()),
            )
            row = self.conn.execute(
                "SELECT * FROM watches WHERE mmsi=? AND topic=? AND server=?",
                (mmsi, topic, server),
            ).fetchone()
            self.conn.commit()
            return dict(row)

    def track_only(
        self,
        mmsi: str,
        topic: str,
        server: str,
        route_id: str | None,
        owner: str | None = None,
    ) -> tuple[dict, list[str]]:
        """Save this watch as the one ship for its topic and server.

        Every other ship on the same topic and server is dropped in the same
        transaction, so switching ships never leaves alerts for the old one.

        With an owner, a topic another browser already uses raises TopicTaken,
        so nobody can take over someone else's alerts by typing their topic.
        A watch from before owners existed is claimed by the first browser
        that saves its topic again.
        Returns (watch, removed MMSIs).
        """
        with _lock, self.conn:
            if owner is not None:
                taken = self.conn.execute(
                    """
                    SELECT 1 FROM watches
                    WHERE topic=? AND server=? AND owner IS NOT NULL AND owner<>?
                    LIMIT 1
                    """,
                    (topic, server, owner),
                ).fetchone()
                if taken:
                    raise TopicTaken(topic)
            self.conn.execute(
                """
                INSERT INTO watches (mmsi, topic, server, route_id, created_at, owner)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(mmsi, topic, server) DO UPDATE SET
                    route_id=excluded.route_id,
                    owner=COALESCE(excluded.owner, watches.owner)
                """,
                (mmsi, topic, server, route_id, time.time(), owner),
            )
            others = self.conn.execute(
                "SELECT id, mmsi FROM watches WHERE topic=? AND server=? AND mmsi<>? ORDER BY id",
                (topic, server, mmsi),
            ).fetchall()
            for row in others:
                self.conn.execute("DELETE FROM watches WHERE id=?", (row[0],))
                self.conn.execute("DELETE FROM alerts WHERE watch_id=?", (row[0],))
            watch = self.conn.execute(
                "SELECT * FROM watches WHERE mmsi=? AND topic=? AND server=?",
                (mmsi, topic, server),
            ).fetchone()
        return dict(watch), [str(row[1]) for row in others]

    def delete_watches_for(self, mmsi: str, owner: str | None = None) -> None:
        """Drop a ship's watches; with an owner, only that browser's."""
        with _lock:
            if owner is None:
                rows = self.conn.execute("SELECT id FROM watches WHERE mmsi=?", (mmsi,)).fetchall()
            else:
                rows = self.conn.execute(
                    "SELECT id FROM watches WHERE mmsi=? AND owner=?", (mmsi, owner)
                ).fetchall()
            for row in rows:
                self.conn.execute("DELETE FROM watches WHERE id=?", (row[0],))
                self.conn.execute("DELETE FROM alerts WHERE watch_id=?", (row[0],))
            self.conn.commit()

    def delete_watch(self, watch_id: int, owner: str | None = None) -> bool:
        """Drop one watch; with an owner, only if it is theirs. True if removed."""
        with _lock:
            if owner is None:
                cur = self.conn.execute("DELETE FROM watches WHERE id=?", (watch_id,))
            else:
                cur = self.conn.execute(
                    "DELETE FROM watches WHERE id=? AND owner=?", (watch_id, owner)
                )
            if cur.rowcount:
                self.conn.execute("DELETE FROM alerts WHERE watch_id=?", (watch_id,))
            self.conn.commit()
            return bool(cur.rowcount)

    def watches(self, owner: str | None = None) -> list[dict]:
        """Every watch, or with an owner only that browser's."""
        with _lock:
            if owner is None:
                rows = self.conn.execute("SELECT * FROM watches ORDER BY id DESC").fetchall()
            else:
                rows = self.conn.execute(
                    "SELECT * FROM watches WHERE owner=? ORDER BY id DESC", (owner,)
                ).fetchall()
            return [dict(r) for r in rows]

    def watch_count(self, owner: str | None = None) -> int:
        with _lock:
            if owner is None:
                row = self.conn.execute("SELECT COUNT(*) FROM watches").fetchone()
            else:
                row = self.conn.execute(
                    "SELECT COUNT(*) FROM watches WHERE owner=?", (owner,)
                ).fetchone()
            return int(row[0])

    def has_watch(self, owner: str, mmsi: str, topic: str, server: str) -> bool:
        with _lock:
            row = self.conn.execute(
                "SELECT 1 FROM watches WHERE owner=? AND mmsi=? AND topic=? AND server=?",
                (owner, mmsi, topic, server),
            ).fetchone()
            return row is not None

    def watches_for(self, mmsi: str) -> list[dict]:
        with _lock:
            rows = self.conn.execute("SELECT * FROM watches WHERE mmsi=?", (mmsi,)).fetchall()
            return [dict(r) for r in rows]

    def watched_mmsis(self) -> list[str]:
        with _lock:
            rows = self.conn.execute("SELECT DISTINCT mmsi FROM watches").fetchall()
            return [r[0] for r in rows]

    def set_position(
        self,
        mmsi: str,
        lat: float,
        lon: float,
        sog: float | None,
        cog: float | None,
        source: str,
        nav_status: int | None = None,
        destination: str | None = None,
    ) -> None:
        now = time.time()
        with _lock:
            self.conn.execute(
                """
                INSERT INTO positions (mmsi, lat, lon, sog, cog, ts, source, nav_status, destination)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(mmsi) DO UPDATE SET
                    lat=excluded.lat, lon=excluded.lon, sog=excluded.sog,
                    cog=excluded.cog, ts=excluded.ts, source=excluded.source,
                    nav_status=COALESCE(excluded.nav_status, positions.nav_status),
                    destination=COALESCE(excluded.destination, positions.destination)
                """,
                (mmsi, lat, lon, sog, cog, now, source, nav_status, destination),
            )
            last = self.conn.execute(
                "SELECT lat, lon FROM breadcrumbs WHERE mmsi=? ORDER BY id DESC LIMIT 1",
                (mmsi,),
            ).fetchone()
            if last is None or abs(last[0] - lat) > 1e-4 or abs(last[1] - lon) > 1e-4:
                self.conn.execute(
                    "INSERT INTO breadcrumbs (mmsi, lat, lon, ts) VALUES (?, ?, ?, ?)",
                    (mmsi, lat, lon, now),
                )
                extra = self.conn.execute(
                    """
                    SELECT id FROM breadcrumbs WHERE mmsi=? ORDER BY id DESC LIMIT 1 OFFSET 400
                    """,
                    (mmsi,),
                ).fetchone()
                if extra:
                    self.conn.execute(
                        "DELETE FROM breadcrumbs WHERE mmsi=? AND id<=?",
                        (mmsi, extra[0]),
                    )
            self.conn.commit()

    def position_count(self) -> int:
        with _lock:
            row = self.conn.execute(
                "SELECT COUNT(*) FROM positions WHERE lat IS NOT NULL"
            ).fetchone()
            return int(row[0])

    def position(self, mmsi: str) -> dict | None:
        with _lock:
            row = self.conn.execute("SELECT * FROM positions WHERE mmsi=?", (mmsi,)).fetchone()
            return dict(row) if row else None

    def trail(self, mmsi: str, limit: int = 250) -> list[list[float]]:
        with _lock:
            rows = self.conn.execute(
                "SELECT lat, lon FROM breadcrumbs WHERE mmsi=? ORDER BY id DESC LIMIT ?",
                (mmsi, limit),
            ).fetchall()
        pts = [[r[0], r[1]] for r in rows]
        pts.reverse()
        return pts

    def set_assumed(self, mmsi: str, route_id: str | None) -> None:
        with _lock:
            if not route_id:
                self.conn.execute("DELETE FROM assumed WHERE mmsi=?", (mmsi,))
            else:
                self.conn.execute(
                    """
                    INSERT INTO assumed (mmsi, route_id) VALUES (?, ?)
                    ON CONFLICT(mmsi) DO UPDATE SET route_id=excluded.route_id
                    """,
                    (mmsi, route_id),
                )
            self.conn.commit()

    def assumed(self, mmsi: str) -> str | None:
        with _lock:
            row = self.conn.execute("SELECT route_id FROM assumed WHERE mmsi=?", (mmsi,)).fetchone()
            return row[0] if row else None

    def set_destination(self, mmsi: str, destination: str) -> None:
        dest = (destination or "").strip()
        if not dest:
            return
        with _lock:
            self.conn.execute(
                """
                INSERT INTO positions (mmsi, destination, ts, source)
                VALUES (?, ?, ?, 'ais-static')
                ON CONFLICT(mmsi) DO UPDATE SET destination=excluded.destination
                """,
                (mmsi, dest, time.time()),
            )
            self.conn.commit()

    def alert_tag(self, watch_id: int) -> str | None:
        return self.alert_state(watch_id)["tag"]

    def alert_state(self, watch_id: int) -> dict:
        with _lock:
            row = self.conn.execute(
                "SELECT last_tag, last_eta, last_at, sent_log FROM alerts WHERE watch_id=?",
                (watch_id,),
            ).fetchone()
            if not row:
                return {"tag": None, "eta": None, "at": None, "sent": {}}
            return {"tag": row[0], "eta": row[1], "at": row[2], "sent": _sent_log(row[3])}

    def set_alert_tag(
        self,
        watch_id: int,
        status: str,
        tag: str,
        eta: float | None = None,
    ) -> None:
        with _lock:
            self.conn.execute(
                """
                INSERT INTO alerts (watch_id, last_status, last_tag, last_at, last_eta)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(watch_id) DO UPDATE SET
                    last_status=excluded.last_status,
                    last_tag=excluded.last_tag,
                    last_at=excluded.last_at,
                    last_eta=excluded.last_eta
                """,
                (watch_id, status, tag, time.time(), eta),
            )
            self.conn.commit()

    def mark_sent(self, watch_id: int, tag: str | None) -> None:
        """Log an alert actually pushed (tag -> when). None re-arms the watch."""
        with _lock:
            row = self.conn.execute(
                "SELECT sent_log FROM alerts WHERE watch_id=?", (watch_id,)
            ).fetchone()
            sent = {} if tag is None or not row else _sent_log(row[0])
            if tag is not None:
                sent[tag] = time.time()
            self.conn.execute(
                """
                INSERT INTO alerts (watch_id, sent_log) VALUES (?, ?)
                ON CONFLICT(watch_id) DO UPDATE SET sent_log=excluded.sent_log
                """,
                (watch_id, json.dumps(sent) if sent else None),
            )
            self.conn.commit()


def _sent_log(raw: str | None) -> dict[str, float]:
    try:
        data = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(k): float(v) for k, v in data.items() if isinstance(v, (int, float))}

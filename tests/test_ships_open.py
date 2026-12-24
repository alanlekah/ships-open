"""Ships Open is public: each browser sees and changes only its own watches.

There is no login. Every browser sends a random id (X-Ships-Open-Id) and its
watches belong to it. Limits keep strangers from making the server spam ntfy.sh.
"""

from __future__ import annotations

import sqlite3
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

import app.main as main
import app.worker as worker
from app import guard, ntfy
from app.store import Store

UTOPIA = "311001259"
RESILIENT = "311001056"
SCARLET = "311000807"
VALIANT = "311000983"
SERVER = "https://ntfy.sh"
ANNA = "anna-browser-0123456789abcdef"
FRIEND = "friend-browser-0123456789abcd"


class _FakeAis:
    def __init__(self):
        self.mmsis: list[str] = []

    def set_mmsis(self, mmsis):
        self.mmsis = list(mmsis)


@pytest.fixture
def site(monkeypatch, tmp_path):
    store = Store(tmp_path / "w.db")
    monkeypatch.setattr(main.app.state, "store", store, raising=False)
    monkeypatch.setattr(main.app.state, "ais", _FakeAis(), raising=False)
    monkeypatch.setattr(main.app.state, "land", None, raising=False)
    monkeypatch.setattr(worker, "_hot", {})
    guard.reset()

    def client(owner: str | None):
        headers = {guard.OWNER_HEADER: owner} if owner else {}
        return TestClient(main.app, headers=headers)

    return client, store


def _track(c, mmsi, topic, expect=200):
    r = c.post("/api/watches", json={"mmsi": mmsi, "topic": topic, "server": SERVER})
    assert r.status_code == expect, r.text
    return r.json()


def _mine(c):
    return sorted((w["mmsi"], w["topic"]) for w in c.get("/api/watches").json())


def test_each_browser_sees_only_its_own_watches(site):
    client, _ = site
    anna, friend = client(ANNA), client(FRIEND)
    _track(anna, UTOPIA, "anna-topic")
    _track(friend, RESILIENT, "friend-topic")

    assert _mine(anna) == [(UTOPIA, "anna-topic")]
    assert _mine(friend) == [(RESILIENT, "friend-topic")]


def test_a_browser_without_an_id_sees_nothing_and_cannot_save(site):
    client, _ = site
    _track(client(ANNA), UTOPIA, "anna-topic")
    anon = client(None)

    assert anon.get("/api/watches").json() == []
    _track(anon, UTOPIA, "anon-topic", expect=400)
    # A malformed id counts as none.
    assert client("short").get("/api/watches").json() == []


def test_nobody_can_take_over_someone_elses_topic(site):
    client, store = site
    anna, friend = client(ANNA), client(FRIEND)
    _track(anna, UTOPIA, "anna-topic")

    r = friend.post("/api/watches", json={"mmsi": RESILIENT, "topic": "anna-topic", "server": SERVER})

    assert r.status_code == 409
    assert "already used" in r.json()["detail"]
    # Anna's ship is still on her topic.
    assert [(w["mmsi"], w["owner"]) for w in store.watches()] == [(UTOPIA, ANNA)]


def test_nobody_can_drop_someone_elses_watch(site):
    client, store = site
    anna, friend = client(ANNA), client(FRIEND)
    watch = _track(anna, UTOPIA, "anna-topic")["watch"]

    assert friend.delete(f"/api/watches/{watch['id']}").status_code == 404
    assert friend.delete(f"/api/watches/ship/{UTOPIA}").status_code == 200
    assert _mine(anna) == [(UTOPIA, "anna-topic")]

    assert anna.delete(f"/api/watches/{watch['id']}").status_code == 200
    assert store.watches() == []


def test_a_watch_from_before_ships_open_goes_to_the_first_browser_that_saves_it(site):
    # Anna's live watch has no owner until her browser loads the new site.
    client, store = site
    store.track_only(UTOPIA, "anna-topic", SERVER, None)
    anna, friend = client(ANNA), client(FRIEND)

    res = _track(anna, UTOPIA, "anna-topic")

    assert res["removed"] == []
    assert res["watch"]["owner"] == ANNA
    assert _mine(anna) == [(UTOPIA, "anna-topic")]
    _track(friend, UTOPIA, "anna-topic", expect=409)


def test_one_browser_can_follow_three_ships(site):
    client, _ = site
    anna = client(ANNA)
    for i, ship in enumerate((UTOPIA, RESILIENT, SCARLET)):
        _track(anna, ship, f"anna-{i}")

    r = anna.post("/api/watches", json={"mmsi": VALIANT, "topic": "anna-3", "server": SERVER})
    assert r.status_code == 409
    # Switching the ship on a topic they already use is still fine.
    _track(anna, VALIANT, "anna-0")
    assert len(_mine(anna)) == 3


def test_the_site_says_it_is_full_instead_of_taking_more(site, monkeypatch):
    client, _ = site
    monkeypatch.setattr(guard, "MAX_WATCHES_TOTAL", 1)
    _track(client(ANNA), UTOPIA, "anna-topic")

    r = client(FRIEND).post("/api/watches", json={"mmsi": RESILIENT, "topic": "f", "server": SERVER})

    assert r.status_code == 503
    assert "full" in r.json()["detail"]


def test_resaving_on_every_page_load_is_not_rate_limited(site):
    client, _ = site
    anna = client(ANNA)
    for _ in range(40):
        _track(anna, UTOPIA, "anna-topic")
    assert _mine(anna) == [(UTOPIA, "anna-topic")]


def test_new_watches_are_rate_limited(site):
    client, _ = site
    anna = client(ANNA)
    # Switching ships over and over on one topic: 20 new saves an hour.
    ships = (UTOPIA, RESILIENT)
    for i in range(20):
        _track(anna, ships[i % 2], "anna-topic")
    _track(anna, ships[20 % 2], "anna-topic", expect=429)


def test_test_pings_are_rate_limited(site, monkeypatch):
    client, _ = site
    sent: list[str] = []

    def post(url, **kw):
        sent.append(url)
        return httpx.Response(200, request=httpx.Request("POST", url))

    monkeypatch.setattr(ntfy.httpx, "post", post)
    monkeypatch.delenv("NTFY_RELAY_URL", raising=False)
    anna = client(ANNA)
    codes = [
        anna.post("/api/ntfy-test", json={"topic": "anna-topic", "server": SERVER}).status_code
        for _ in range(4)
    ]

    assert codes == [200, 200, 200, 429]
    assert len(sent) == 3
    # Another browser cannot keep pinging the same topic either.
    r = client(FRIEND).post("/api/ntfy-test", json={"topic": "anna-topic", "server": SERVER})
    assert r.status_code == 429
    assert len(sent) == 3


def test_test_ping_says_ships_open(site, monkeypatch):
    client, _ = site
    titles: list[str] = []

    def post(url, headers=None, **kw):
        titles.append(headers["Title"])
        return httpx.Response(200, request=httpx.Request("POST", url))

    monkeypatch.setattr(ntfy.httpx, "post", post)
    monkeypatch.delenv("NTFY_RELAY_URL", raising=False)
    assert client(ANNA).post("/api/ntfy-test", json={"topic": "t1", "server": SERVER}).status_code == 200
    assert titles == ["Ships Open test"]


def test_only_an_admin_can_set_a_ships_route(site, monkeypatch):
    client, store = site
    body = {"mmsi": UTOPIA, "route_id": None}
    monkeypatch.delenv("SHIPSOPEN_ADMIN_TOKEN", raising=False)
    assert client(ANNA).post("/api/assume", json=body).status_code == 403

    monkeypatch.setenv("SHIPSOPEN_ADMIN_TOKEN", "s3cret-admin-token")
    c = client(ANNA)
    assert c.post("/api/assume", json=body, headers={"X-Admin-Token": "wrong"}).status_code == 403
    assert c.post("/api/assume", json=body, headers={"X-Admin-Token": "s3cret-admin-token"}).status_code == 200


def test_custom_ships_are_capped_but_the_catalog_is_not(site, monkeypatch):
    client, _ = site
    pred = SimpleNamespace(public=lambda: {"status": "idle"})
    monkeypatch.setattr(main, "prediction_for", lambda *a, **k: pred)
    monkeypatch.setattr(main, "CUSTOM_HOT_MAX", 2)
    c = client(ANNA)

    assert c.get("/api/state/12345").status_code == 400
    assert c.get("/api/state/100000001").status_code == 200
    assert c.get("/api/state/100000002").status_code == 200
    assert c.get("/api/state/100000003").status_code == 503
    # One already being followed still loads, and so does every catalog ship.
    assert c.get("/api/state/100000001").status_code == 200
    assert c.get(f"/api/state/{UTOPIA}").status_code == 200


def test_api_docs_are_not_public(site):
    client, _ = site
    c = client(None)
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert c.get(path).status_code == 404


def test_an_old_database_gets_the_owner_column(tmp_path):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute(
        """
        CREATE TABLE watches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            mmsi TEXT NOT NULL, topic TEXT NOT NULL, server TEXT NOT NULL,
            route_id TEXT, created_at REAL NOT NULL,
            UNIQUE(mmsi, topic, server)
        )
        """
    )
    conn.execute(
        "INSERT INTO watches (mmsi, topic, server, created_at) VALUES (?, ?, ?, 0)",
        (UTOPIA, "anna-topic", SERVER),
    )
    conn.commit()
    conn.close()

    store = Store(path)

    assert [(w["mmsi"], w["owner"]) for w in store.watches()] == [(UTOPIA, None)]

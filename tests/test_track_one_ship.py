"""Tracking a ship replaces the previous ship on the same ntfy topic.

Watches used to be additive, so after switching ships people kept getting pings
for the old one.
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

RESILIENT = "311001056"
UTOPIA = "311001259"
SCARLET = "311000807"
TOPIC = "anna-casino-test"
OTHER_TOPIC = "friend-casino-test"
THIRD_TOPIC = "third-casino-test"
SERVER = "https://ntfy.sh"
OWNER = "anna-browser-0123456789abcdef"


class _FakeAis:
    def __init__(self):
        self.mmsis: list[str] = []

    def set_mmsis(self, mmsis):
        self.mmsis = list(mmsis)


@pytest.fixture
def api(monkeypatch, tmp_path):
    store = Store(tmp_path / "w.db")
    monkeypatch.setattr(main.app.state, "store", store, raising=False)
    monkeypatch.setattr(main.app.state, "ais", _FakeAis(), raising=False)
    monkeypatch.setattr(worker, "_hot", {})
    guard.reset()
    return TestClient(main.app, headers={guard.OWNER_HEADER: OWNER}), store


def _track(client, mmsi, topic=TOPIC):
    r = client.post("/api/watches", json={"mmsi": mmsi, "topic": topic, "server": SERVER})
    assert r.status_code == 200, r.text
    return r.json()


def _listed(client):
    return sorted((w["mmsi"], w["topic"]) for w in client.get("/api/watches").json())


def test_tracking_utopia_replaces_resilient_lady_on_the_same_topic(api, caplog):
    client, store = api
    old = _track(client, RESILIENT)["watch"]
    store.set_alert_tag(old["id"], "underway_closed", "moving", eta=40.0)
    store.mark_sent(old["id"], "moving")

    caplog.set_level("INFO", logger="shipsopen")
    res = _track(client, UTOPIA)

    assert res["removed"] == [RESILIENT]
    assert res["watch"]["mmsi"] == UTOPIA
    assert _listed(client) == [(UTOPIA, TOPIC)]
    # The old watch's de-dupe row goes with it.
    assert store.alert_state(old["id"])["tag"] is None
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("watch replace")]
    assert lines == [f"watch replace mmsi={UTOPIA} removed=[{RESILIENT}]"]


def test_a_watch_on_another_topic_is_not_removed(api):
    client, store = api
    _track(client, RESILIENT)
    _track(client, RESILIENT, topic=OTHER_TOPIC)
    _track(client, SCARLET, topic=THIRD_TOPIC)

    res = _track(client, UTOPIA)

    assert res["removed"] == [RESILIENT]
    assert _listed(client) == [
        (SCARLET, THIRD_TOPIC),
        (RESILIENT, OTHER_TOPIC),
        (UTOPIA, TOPIC),
    ]


def test_a_watch_on_another_server_is_not_removed(tmp_path):
    store = Store(tmp_path / "w.db")
    store.conn.execute(
        "INSERT INTO watches (mmsi, topic, server, route_id, created_at) VALUES (?, ?, ?, NULL, 0)",
        (RESILIENT, TOPIC, "https://ntfy.example"),
    )
    store.conn.commit()
    store.track_only(RESILIENT, TOPIC, SERVER, None)

    _, removed = store.track_only(UTOPIA, TOPIC, SERVER, None)

    assert removed == [RESILIENT]
    assert sorted((w["mmsi"], w["server"]) for w in store.watches()) == [
        (RESILIENT, "https://ntfy.example"),
        (UTOPIA, SERVER),
    ]


def test_tracking_the_same_ship_again_keeps_its_alert_state(api):
    # The page re-saves the watch on every load; that must not re-arm alerts.
    client, store = api
    first = _track(client, UTOPIA)["watch"]
    store.set_alert_tag(first["id"], "open", "open")
    store.mark_sent(first["id"], "open")

    again = _track(client, UTOPIA)

    assert again["removed"] == []
    assert again["watch"]["id"] == first["id"]
    state = store.alert_state(first["id"])
    assert state["tag"] == "open"
    assert "open" in state["sent"]


def test_a_failed_replace_rolls_back(tmp_path):
    store = Store(tmp_path / "w.db")
    old, _ = store.track_only(RESILIENT, TOPIC, SERVER, None)
    store.set_alert_tag(old["id"], "underway_closed", "moving", eta=40.0)
    store.conn.execute(
        """
        CREATE TRIGGER no_deletes BEFORE DELETE ON alerts
        BEGIN SELECT RAISE(ABORT, 'disk full'); END
        """
    )
    store.conn.commit()

    with pytest.raises(sqlite3.DatabaseError):
        store.track_only(UTOPIA, TOPIC, SERVER, None)

    assert [w["mmsi"] for w in store.watches()] == [RESILIENT]
    assert store.watches()[0]["id"] == old["id"]
    assert store.alert_state(old["id"])["tag"] == "moving"


def _pred(mmsi, status, eta):
    names = {RESILIENT: "Resilient Lady", UTOPIA: "Utopia of the Seas"}
    return SimpleNamespace(
        mmsi=mmsi,
        name=names[mmsi],
        status=status,
        eta_min=eta,
        sog=14.0,
        inbound=False,
        dist_to_land_nm=4.0,
        route_name="Government Cut",
        remaining_nm=3.0,
        assume_channel_kt=None,
        assume_sea_kt=None,
        sea_nm=0.0,
        eta_local=None,
        note="",
    )


def test_worker_only_pings_utopia_after_the_switch(api, monkeypatch):
    import time

    client, store = api
    clock = {"t": 1_794_870_000.0}
    monkeypatch.setattr(time, "time", lambda: clock["t"])
    preds = {
        RESILIENT: _pred(RESILIENT, "underway_closed", 50.0),
        UTOPIA: _pred(UTOPIA, "underway_closed", 70.0),
    }
    evaluated: list[str] = []

    def prediction_for(_store, _land, mmsi):
        evaluated.append(mmsi)
        return preds[mmsi]

    pushes: list[tuple[str, dict]] = []

    def post(url, headers=None, **kw):
        pushes.append((url, headers))
        return httpx.Response(200, request=httpx.Request("POST", url))

    monkeypatch.setattr(worker, "fix_is_live", lambda *a, **k: True)
    monkeypatch.setattr(worker, "prediction_for", prediction_for)
    monkeypatch.delenv("NTFY_RELAY_URL", raising=False)
    monkeypatch.setattr(ntfy.httpx, "post", post)
    worker._docked_since.clear()
    worker._ntfy_retry.clear()

    # Resilient Lady is underway on Anna's topic: the old behaviour, one ping.
    old = _track(client, RESILIENT)["watch"]
    store.set_alert_tag(old["id"], "waiting_to_sail", "waiting")
    worker._hot.clear()
    worker.tick(store, None)
    assert [h["Title"] for _, h in pushes] == ["Resilient Lady is moving"]

    # Anna picks Utopia. Resilient Lady's next milestone would be due now.
    _track(client, UTOPIA)
    worker._hot.clear()
    preds[RESILIENT] = _pred(RESILIENT, "underway_closed", 29.0)
    pushes.clear()
    evaluated.clear()
    clock["t"] += 600
    worker.tick(store, None)

    assert evaluated == [UTOPIA]
    assert [(url, h["Title"]) for url, h in pushes] == [
        (f"{SERVER}/{TOPIC}", "Utopia of the Seas is moving")
    ]
    # Priority rule unchanged: default 3, only "no location" is loud.
    assert [h["Priority"] for _, h in pushes] == ["3"]
    assert ntfy.MAX_PRIORITY == 3
    assert ntfy.URGENT_PRIORITY == 5
    assert worker.URGENT_TAGS == {"lost"}

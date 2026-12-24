from pathlib import Path

from app.store import Store


def test_watch_roundtrip(tmp_path: Path):
    store = Store(tmp_path / "t.db")
    w = store.add_watch("311001178", "icon-tables", "https://ntfy.sh", "miami")
    assert w["mmsi"] == "311001178"
    again = store.add_watch("311001178", "icon-tables", "https://ntfy.sh", "tampa")
    assert again["id"] == w["id"]
    assert store.watches_for("311001178")[0]["route_id"] == "tampa"
    store.set_position("311001178", 25.77, -80.17, 6.5, 90, "ais", nav_status=5)
    pos = store.position("311001178")
    assert pos["sog"] == 6.5
    assert pos["nav_status"] == 5
    store.set_destination("311001178", "COCOCAY")
    assert store.position("311001178")["destination"] == "COCOCAY"
    assert store.trail("311001178")[-1] == [25.77, -80.17]
    store.set_alert_tag(w["id"], "underway_closed", "moving", eta=110.5)
    state = store.alert_state(w["id"])
    assert state["tag"] == "moving"
    assert state["eta"] == 110.5
    assert state["at"]

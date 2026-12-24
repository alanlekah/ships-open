from types import SimpleNamespace

from app.worker import _lowest_crossed, _message, _next_tag, fix_is_live, track_tag


def _p(status="underway_closed", eta=80.0):
    return SimpleNamespace(status=status, eta_min=eta)


def test_milestones_fire_once_as_eta_drops():
    assert _lowest_crossed(110, 88) == 90
    assert _lowest_crossed(88, 88) is None
    assert _lowest_crossed(100, 55) == 60
    assert _lowest_crossed(100, 14) == 15
    assert _lowest_crossed(None, 40) is None


def test_underway_sends_updates_not_just_moving():
    p = _p(eta=88)
    assert _next_tag("moving", p, last_eta=110) == "t90"
    assert _next_tag("t90", p, last_eta=88) is None
    p60 = _p(eta=58)
    assert _next_tag("t90", p60, last_eta=88) == "t60"
    p30 = _p(eta=28)
    assert _next_tag("t60", p30, last_eta=58) == "t30"
    p15 = _p(status="open_soon", eta=14)
    assert _next_tag("t30", p15, last_eta=28) == "t15"


def test_revision_when_the_opening_line_moves_farther_out():
    p = _p(eta=45)
    assert _next_tag("still_closed", p, last_eta=20) == "eta"


def test_revision_when_eta_improves_between_milestones():
    p = _p(eta=70)
    now = 1_000_000.0
    assert _next_tag("t90", p, last_eta=88, last_at=now - 9 * 60, now=now) == "eta"
    assert _next_tag("t90", p, last_eta=88, last_at=now - 60, now=now) is None


def test_catchup_after_moving_without_stored_eta():
    p = _p(eta=100)
    now = 1_000_000.0
    assert _next_tag("moving", p, last_eta=None, last_at=None, now=now) is None
    assert _next_tag("moving", p, last_eta=None, last_at=now - 30, now=now) is None
    assert _next_tag("moving", p, last_eta=None, last_at=now - 120, now=now) == "eta"


def test_new_sailaway_after_previous_open_rearms_watch():
    p = _p(eta=70)
    p.dist_to_land_nm = 0.4
    now = 1_000_000.0
    assert _next_tag("open", p, last_eta=0.0, last_at=now - 60, now=now) == "still_closed"
    offshore = _p(eta=70)
    offshore.dist_to_land_nm = 2.8
    assert _next_tag("open", offshore, last_eta=0.0, last_at=now - 60, now=now) is None
    assert _next_tag("outside", p, last_eta=0.0, last_at=now - 60, now=now) is None
    p.inbound = False
    assert _next_tag("open", p, last_eta=0.0, last_at=now - 4 * 3600, now=now) == "moving"
    assert _next_tag("outside", p, last_eta=0.0, last_at=now - 4 * 3600, now=now) == "moving"


def test_open_then_unknown_direction_near_land_is_not_a_sailaway():
    # 10 Nov 2026: Resilient Lady docking at Puerto Plata got "is moving".
    docking = _p(eta=60)
    docking.dist_to_land_nm = 0.8
    docking.inbound = None
    now = 1_000_000.0
    assert _next_tag("open", docking, last_eta=0.0, last_at=now - 40 * 3600, now=now) is None
    assert _next_tag("outside", docking, last_eta=0.0, last_at=now - 40 * 3600, now=now) is None



def test_docking_crawl_after_arriving_is_not_a_sailaway():
    # Inside the pier pin radius the direction is unknown, not outbound.
    crawl = _p(eta=25)
    crawl.inbound = None
    assert _next_tag("arriving", crawl) is None
    leaving = _p(eta=25)
    leaving.inbound = False
    assert _next_tag("arriving", leaving) == "moving"

def test_inbound_still_does_not_look_like_progress():
    arriving = SimpleNamespace(status="arriving", eta_min=None)
    assert _next_tag("moving", arriving) == "arriving"
    assert _next_tag("arriving", arriving) is None


def test_open_then_inbound_does_not_rearm_a_sailaway():
    arriving = SimpleNamespace(status="arriving", eta_min=None, inbound=True)
    underway = SimpleNamespace(status="underway_closed", eta_min=70, inbound=True)
    now = 1_000_000.0
    assert _next_tag("open", arriving, last_eta=0.0, last_at=now - 4 * 3600, now=now) == "arriving"
    assert _next_tag("open", underway, last_eta=0.0, last_at=now - 4 * 3600, now=now) is None


def test_countdown_is_not_reset_by_a_false_arriving_blip():
    soon = _p(status="open_soon", eta=18)
    arriving = SimpleNamespace(status="arriving", eta_min=None)
    assert _next_tag("t30", arriving, last_eta=18) is None
    assert _next_tag("t30", soon, last_eta=18) is None
    assert _next_tag("eta", arriving, last_eta=18) is None


def test_arrival_movement_notifies_without_calling_it_a_sailaway():
    from app.worker import SILENT_TAGS

    p = SimpleNamespace(
        status="arriving",
        eta_min=None,
        name="MSC World America",
        route_name="Miami · Government Cut",
    )
    assert "arriving" not in SILENT_TAGS
    assert _next_tag(None, p) == "arriving"
    assert _next_tag("arriving", p) is None
    title, body, tags = _message("arriving", p)
    assert title == "MSC World America is coming in"
    assert "not leaving" in body
    assert "should be open" not in body
    assert tags == "ship"


def test_a_dark_watch_sends_one_no_location_alert():
    now = 1_000_000.0
    assert fix_is_live({"lat": 25.7, "lon": -76.4, "ts": now - 30, "source": "ais"}, now)
    assert not fix_is_live({"lat": 25.7, "lon": -76.4, "ts": now - 20 * 60, "source": "ais"}, now)
    assert not fix_is_live({"lat": 25.0, "lon": -77.3, "ts": now - 10, "source": "guess"}, now)
    assert not fix_is_live(None, now)

    p = SimpleNamespace(status="open", eta_min=0, name="Utopia of the Seas")
    assert track_tag("open", p, live=False) == "lost"
    assert track_tag("lost", p, live=False) is None
    title, body, tags = _message("lost", p)
    assert title.endswith("no location")
    assert "paused" in body
    assert tags == "warning"
    # A real fix after the outage can announce the current state again.
    assert track_tag("lost", p, live=True) == "open"


def _replay(monkeypatch, tmp_path, steps, prior=None, pushes=None):
    """Drive worker.tick() over (seconds, prediction[, live]) steps; return pushed tags.

    Pushes go through the real ntfy.publish with the HTTP call mocked; pass a
    list as `pushes` to get (seconds, headers) for each one.
    """
    import time

    import httpx

    import app.worker as worker
    from app.store import Store

    clock = {"t": 1_793_600_000.0}
    monkeypatch.setattr(time, "time", lambda: clock["t"])
    store = Store(tmp_path / "w.db")
    watch = store.add_watch("311000807", "spamtest", "https://ntfy.sh", None)
    if prior:
        store.set_alert_tag(watch["id"], prior[0], prior[1])
    sent = [] if pushes is None else pushes
    current = {}

    def post(url, headers=None, **kw):
        sent.append((clock["t"] - 1_793_600_000.0, headers))
        return httpx.Response(200, request=httpx.Request("POST", url))

    monkeypatch.setattr(worker, "fix_is_live", lambda *a, **k: current["live"])
    monkeypatch.setattr(worker, "prediction_for", lambda *a, **k: current["p"])
    monkeypatch.delenv("NTFY_RELAY_URL", raising=False)
    monkeypatch.setattr(worker.ntfy.httpx, "post", post)
    getattr(worker, "_docked_since", {}).clear()
    tags = []
    real_log = worker.log.info

    def spy(msg, *args):
        if msg.startswith("ntfy tag="):
            tags.append(args[0])
        real_log(msg, *args)

    monkeypatch.setattr(worker.log, "info", spy)
    for at, pred, *live in steps:
        clock["t"] = 1_793_600_000.0 + at
        current["p"] = pred
        current["live"] = live[0] if live else True
        worker.tick(store, None)
    assert len(tags) == len(sent)
    # Only "no location" breaks through Do Not Disturb.
    for tag, (_, headers) in zip(tags, sent, strict=True):
        if tag == "lost":
            assert headers["Priority"] == "5"
        else:
            assert int(headers["Priority"]) <= 3, tag
    return tags, store, watch


def _pred(status, eta=None, sog=14.0, dist=9.0, inbound=None):
    return SimpleNamespace(
        mmsi="311000807",
        name="Scarlet Lady",
        status=status,
        eta_min=eta,
        sog=sog,
        inbound=inbound,
        dist_to_land_nm=dist,
        route_name="Cozumel",
        remaining_nm=3.0,
        assume_channel_kt=None,
        assume_sea_kt=None,
        sea_nm=0.0,
        eta_local=None,
        note="",
    )


def _frozen_pin_cycles(start, cycles, fresh):
    """The pin can move only every ~5 min; in between it reads as docked."""
    steps = []
    for i in range(cycles):
        base = start + i * 300
        steps.append((base, fresh))
        for k in range(1, 5):
            steps.append((base + k * 60, _pred("waiting_to_sail", sog=0.0)))
    return steps


def test_frozen_tracker_pin_does_not_resend_moving_every_five_minutes(monkeypatch, tmp_path):
    # 2 Nov 2026, 4:05-5:35 AM ET: Scarlet Lady got 12 "is moving" pushes.
    steps = _frozen_pin_cycles(0, 12, _pred("open_soon", eta=15.0))
    tags, _, _ = _replay(monkeypatch, tmp_path, steps, prior=("waiting_to_sail", "waiting"))
    assert tags == ["moving"]


def test_open_moving_open_flap_on_approach_sends_open_once(monkeypatch, tmp_path):
    # 4:30 open, 5:00-5:35 "moving" again, 5:45 open again.
    steps = _frozen_pin_cycles(0, 2, _pred("open_soon", eta=15.0))
    steps += _frozen_pin_cycles(600, 6, _pred("open", eta=0.0))
    steps += _frozen_pin_cycles(2400, 9, _pred("open_soon", eta=15.0, dist=8.5))
    steps += _frozen_pin_cycles(5100, 6, _pred("open", eta=0.0, dist=7.0))
    tags, _, _ = _replay(monkeypatch, tmp_path, steps, prior=("waiting_to_sail", "waiting"))
    assert tags == ["moving", "open"]


def test_a_real_stop_at_the_berth_rearms_the_next_sailaway(monkeypatch, tmp_path):
    from app.worker import DOCK_SETTLE_S

    leave = _pred("underway_closed", eta=60.0)
    steps = [(0, leave)]
    # Alongside for the whole port day.
    steps += [(60 + k * 60, _pred("waiting_to_sail", sog=0.0)) for k in range(DOCK_SETTLE_S // 60 + 2)]
    steps += [(8 * 3600, leave)]
    tags, store, watch = _replay(monkeypatch, tmp_path, steps, prior=("waiting_to_sail", "waiting"))
    assert tags == ["moving", "moving"]
    assert list(store.alert_state(watch["id"])["sent"]) == ["moving"]


def test_same_tag_is_never_pushed_twice_in_a_row():
    from app.worker import REPEAT_COOLDOWN_S, is_repeat

    now = 1_000_000.0
    assert REPEAT_COOLDOWN_S <= 5 * 60
    assert is_repeat("moving", {"moving": now - 3600}, now)
    assert is_repeat("open", {"moving": now - 600, "open": now - 60}, now)
    assert not is_repeat("open", {"moving": now - 60}, now)
    assert not is_repeat("moving", {}, now)
    # ETA revisions may repeat, but not inside the short cooldown.
    assert is_repeat("eta", {"eta": now - 30}, now)
    assert not is_repeat("eta", {"eta": now - REPEAT_COOLDOWN_S - 1}, now)
    # Arriving/moving ping-pong while docking: cooldown, not a long mute.
    log = {"arriving": now - 90, "moving": now - 30}
    assert is_repeat("arriving", log, now)
    assert not is_repeat("arriving", log, now + REPEAT_COOLDOWN_S)


def test_offshore_inbound_open_is_not_news_after_arriving():
    offshore_inbound = _pred("open", eta=0.0, dist=9.0, inbound=True)
    assert _next_tag("arriving", offshore_inbound) is None
    outbound = _pred("open", eta=0.0, dist=9.0, inbound=False)
    assert _next_tag("arriving", outbound) == "open"


# Scarlet Lady breadcrumbs, 2 Nov 2026 (ET), AIS destination MXCZM.
_COZUMEL_APPROACH = [
    ("4:05", 21.14897, -86.54404),
    ("4:30", 21.05803, -86.60119),
    ("5:00", 20.95018, -86.66892),
    ("5:45", 20.79426, -86.77737),
    ("6:32", 20.627395, -86.923935),
    ("6:46", 20.577265, -86.9501816666667),
    ("6:57", 20.5386266666667, -86.953875),
    ("7:01", 20.5313733333333, -86.9535216666667),
]


def test_scarlet_lady_cozumel_approach_is_an_arrival():
    from app.geo import bearing, land_index
    from app.predict import predict

    land = land_index()
    prev = None
    for clock, lat, lon in _COZUMEL_APPROACH:
        cog = bearing(prev, (lat, lon)) if prev else 212.0
        p = predict(
            "311000807", land, lat, lon, sog=14.0, cog=cog, nav_status=0,
            destination="MXCZM", fix_source="ais",
        )
        assert p.inbound is True, clock
        assert p.status not in {"underway_closed", "open_soon"}, clock
        prev = (lat, lon)


def test_scarlet_lady_cozumel_morning_sends_one_alert(monkeypatch, tmp_path):
    from app.geo import bearing, land_index
    from app.predict import predict

    land = land_index()
    steps = []
    prev = None
    for i, (_clock, lat, lon) in enumerate(_COZUMEL_APPROACH):
        cog = bearing(prev, (lat, lon)) if prev else 212.0
        kw = dict(cog=cog, destination="MXCZM", fix_source="ais")
        fresh = predict("311000807", land, lat, lon, sog=14.0, nav_status=0, **kw)
        frozen = predict("311000807", land, lat, lon, sog=0.0, nav_status=5, **kw)
        base = i * 600
        steps.append((base, fresh))
        steps += [(base + k * 60, frozen) for k in range(1, 10)]
        prev = (lat, lon)
    # Overnight at sea the watch already said the casino was open.
    tags, _, _ = _replay(monkeypatch, tmp_path, steps, prior=("open", "open"))
    assert tags == ["arriving"]


def test_short_hop_departure_toward_the_ais_destination_is_still_a_sailaway():
    from app.geo import GEOD, bearing, land_index
    from app.ports import find_port
    from app.predict import predict

    # Two miles out of Philipsburg, AIS already says Basseterre (47 nm on).
    leaving_from = find_port("St. Maarten").point
    bound_for = find_port("Basseterre").point
    course = bearing(leaving_from, bound_for)
    lon, lat, _ = GEOD.fwd(leaving_from[1], leaving_from[0], course, 2.0 * 1852)
    leaving = predict(
        "311000807", land_index(), lat, lon, sog=12.0, cog=course,
        nav_status=0, destination="Basseterre",
    )
    assert leaving.inbound is not True
    assert leaving.status != "arriving"


# Resilient Lady breadcrumbs, 10 Nov 2026, coming into Puerto Plata (unix ts).
_PUERTO_PLATA_APPROACH = [
    (1794313539, 19.95308, -70.82061),
    (1794313854, 19.93434, -70.79996),
    (1794314117, 19.91698, -70.78251),
    (1794314433, 19.8987, -70.7647),
    (1794314750, 19.88057, -70.74805),
    (1794315014, 19.85999, -70.72995),
    (1794315332, 19.8415, -70.71353),
    (1794315650, 19.8268, -70.7009),
    (1794315916, 19.82231, -70.69745),
    (1794316236, 19.82168, -70.69698),
    (1794316555, 19.81264, -70.69133),  # 8:15 AM ET: sent "is moving"
    (1794317142, 19.8066, -70.6984),
    (1794317729, 19.80417, -70.7),
    (1794318317, 19.80372, -70.70005),
]


def test_resilient_lady_puerto_plata_morning_sends_one_alert(monkeypatch, tmp_path):
    from datetime import datetime, timezone

    from app.geo import bearing, land_index, nm_between
    from app.predict import predict

    land = land_index()
    steps = []
    t0 = _PUERTO_PLATA_APPROACH[0][0]
    prev = None
    for ts, lat, lon in _PUERTO_PLATA_APPROACH:
        cog, sog = 160.0, 14.0
        if prev:
            cog = bearing(prev[1:], (lat, lon))
            sog = nm_between(prev[1:], (lat, lon)) / ((ts - prev[0]) / 3600.0)
        now = datetime.fromtimestamp(ts, timezone.utc)
        kw = dict(cog=cog, destination="Puerto Plata, Dominican Rep", fix_source="ais", now=now)
        fresh = predict("311001056", land, lat, lon, sog=sog, nav_status=0, **kw)
        frozen = predict("311001056", land, lat, lon, sog=0.0, nav_status=5, **kw)
        base = ts - t0
        steps.append((base, fresh))
        steps += [(base + k * 60, frozen) for k in range(1, 5)]
        prev = (ts, lat, lon)
    # Overnight at sea the watch already said the casino was open.
    tags, _, _ = _replay(monkeypatch, tmp_path, steps, prior=("open", "open"))
    assert tags == ["arriving"]


def test_a_failing_push_backs_off_instead_of_retrying_every_tick(monkeypatch, tmp_path):
    # A push that keeps failing must not be retried on every tick.
    import time

    import app.worker as worker
    from app.store import Store

    clock = {"t": 1_793_600_000.0}
    monkeypatch.setattr(time, "time", lambda: clock["t"])
    store = Store(tmp_path / "w.db")
    watch = store.add_watch("311000807", "spamtest", "https://ntfy.sh", None)
    store.set_alert_tag(watch["id"], "waiting_to_sail", "waiting")
    monkeypatch.setattr(worker, "fix_is_live", lambda *a, **k: True)
    monkeypatch.setattr(worker, "prediction_for", lambda *a, **k: _pred("underway_closed", eta=40.0))
    worker._docked_since.clear()
    worker._ntfy_retry.clear()
    tries = []
    down = {"v": True}

    def publish(topic, title, *a, **k):
        tries.append(clock["t"] - 1_793_600_000.0)
        if down["v"]:
            raise RuntimeError("Network is unreachable")

    monkeypatch.setattr(worker.ntfy, "publish", publish)
    for i in range(0, 300, 13):  # one tick every 13 s for 5 minutes
        clock["t"] = 1_793_600_000.0 + i
        worker.tick(store, None)
    assert tries == [0, 39, 104, 234]  # 30 s, 60 s, 120 s apart, not 23 tries
    assert store.alert_state(watch["id"])["tag"] == "waiting"

    down["v"] = False
    clock["t"] = 1_793_600_000.0 + 500
    worker.tick(store, None)
    assert store.alert_state(watch["id"])["tag"] == "moving"
    assert watch["id"] not in worker._ntfy_retry


def test_a_whole_sailaway_is_quiet_except_no_location(monkeypatch, tmp_path):
    # Overnight countdowns must not break through Do Not Disturb. A lost
    # location must.
    steps = [
        (0, _pred("underway_closed", eta=100.0)),
        (60, _pred("underway_closed", eta=95.0)),
        (300, _pred("underway_closed", eta=88.0)),
        (900, _pred("underway_closed", eta=105.0)),
        (1800, _pred("underway_closed", eta=58.0)),
        (2700, _pred("underway_closed", eta=44.0)),
        (3600, _pred("underway_closed", eta=29.0)),
        (4500, _pred("open_soon", eta=14.0)),
        (5400, _pred("open", eta=0.0)),
        (5460, _pred("open", eta=0.0)),
        (5700, _pred("underway_closed", eta=5.0, dist=0.5)),
        (6000, _pred("open", eta=0.0)),
        (6600, _pred("open", eta=0.0), False),
        (6660, _pred("open", eta=0.0), False),
    ]
    pushes = []
    tags, _, _ = _replay(monkeypatch, tmp_path, steps, prior=("waiting_to_sail", "waiting"), pushes=pushes)
    assert tags == ["moving", "t90", "eta", "t60", "t45", "t30", "t15", "open", "still_closed", "open", "lost"]
    assert [at for at, _ in pushes] == [0, 300, 900, 1800, 2700, 3600, 4500, 5400, 5700, 6000, 6600]
    assert [(h["Title"], h["Tags"]) for _, h in pushes] == [
        ("Scarlet Lady is moving", "ship"),
        ("Scarlet Lady: casino & shops in ~88 min", "hourglass"),
        ("Scarlet Lady: ETA updated - ~105 min", "hourglass"),
        ("Scarlet Lady: casino & shops in ~58 min", "hourglass"),
        ("Scarlet Lady: casino & shops in ~44 min", "hourglass"),
        ("Scarlet Lady: casino & shops in ~29 min", "hourglass"),
        ("Scarlet Lady: casino & shops in ~14 min", "hourglass"),
        ("Scarlet Lady: casino & shops should be open", "slot_machine"),
        ("Scarlet Lady: casino & shops not open yet", "no_entry"),
        ("Scarlet Lady: casino & shops should be open", "slot_machine"),
        ("Scarlet Lady: no location", "warning"),
    ]
    assert [h["Priority"] for _, h in pushes] == ["3"] * 10 + ["5"]

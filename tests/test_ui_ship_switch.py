"""Browser checks for cancel and switching the watched ship.

A slow Valiant response used to finish after Cancel or after choosing Utopia
and put Valiant back. These tests hold that response (and the watch POST) to
prove the later action wins.
"""

from __future__ import annotations

import json
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright

STATIC = Path(__file__).resolve().parents[1] / "app" / "static"
VALIANT = "311000983"
UTOPIA = "311001259"
SHIPS = [
    {"name": "Valiant Lady", "mmsi": VALIANT, "imo": "1", "line": "Virgin Voyages"},
    {"name": "Utopia of the Seas", "mmsi": UTOPIA, "imo": "2", "line": "Royal Caribbean"},
]


def _state(name: str, mmsi: str) -> dict:
    return {
        "name": name,
        "mmsi": mmsi,
        "status": "underway_closed",
        "status_label": name,
        "note": f"loaded {name}",
        "watch_reason": "Eligible.",
        "eligibility": "eligible_underway",
        "lat": 25.7,
        "lon": -80.0,
        "sog": 10.0,
        "fix_source": "ais",
        "nav_label": "live",
        "dist_to_land_nm": 1.2,
        "remaining_nm": 4.0,
        "path_predicted": [],
        "trail": [],
    }


class _Site(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(STATIC), **kwargs)

    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            self.path = "/index.html"
        elif path.startswith("/static/"):
            self.path = path[len("/static") :]
        else:
            self.send_error(404)
            return
        return super().do_GET()

    def log_message(self, fmt, *args):
        return


def _serve():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Site)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def _ship_name(mmsi: str) -> str:
    return "Utopia of the Seas" if mmsi == UTOPIA else "Valiant Lady"


@pytest.fixture(scope="module")
def site():
    server = _serve()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


@pytest.fixture(scope="module")
def browser():
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            yield browser
            browser.close()
    except Exception as exc:
        pytest.skip(f"Chromium unavailable: {exc}")


def _open(browser, site, viewport, tracking="1", mmsi=VALIANT, name="Valiant Lady"):
    page = browser.new_page(viewport=viewport, has_touch=viewport["width"] < 700)
    page.add_init_script(
        f"""
        localStorage.setItem('cw_mmsi', {json.dumps(mmsi)});
        localStorage.setItem('cw_name', {json.dumps(name)});
        localStorage.setItem('cw_tracking', {json.dumps(tracking)});
        localStorage.setItem('cw_topic', 'ui-test-topic');
        localStorage.setItem('cw_server', 'https://ntfy.sh');
        """
    )
    errors = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page._cw_errors = errors
    return page


def _bind(page, hold_state=None, hold_post=False):
    """Mock /api and /health. hold_state is an MMSI whose GET /state stays pending."""
    watches = []
    seq = {"n": 1}
    held = []
    posts = []
    flags = {"state": hold_state, "post": hold_post}

    def fulfill(route, payload, status=200):
        route.fulfill(
            status=status,
            content_type="application/json",
            body=json.dumps(payload),
        )

    def handle(route):
        req = route.request
        parsed = urlparse(req.url)
        path = parsed.path
        if req.method == "GET" and path == "/api/ships":
            q = (parse_qs(parsed.query).get("q") or [""])[0].lower()
            rows = [s for s in SHIPS if not q or q in s["name"].lower() or q in s["mmsi"]]
            fulfill(route, rows)
            return
        if req.method == "GET" and path == "/api/watches":
            fulfill(route, watches)
            return
        if req.method == "GET" and path == "/health":
            fulfill(route, {"ok": True, "ais": "live", "has_key": True, "watches": len(watches), "cached": 1})
            return
        if req.method == "GET" and path.startswith("/api/state/"):
            mmsi = path.rsplit("/", 1)[-1]
            if flags["state"] == mmsi and not flags.get("held_once"):
                flags["held_once"] = True
                held.append(route)
                return
            fulfill(route, _state(_ship_name(mmsi), mmsi))
            return
        if req.method == "POST" and path == "/api/watches":
            body = json.loads(req.post_data or "{}")
            posts.append(body)
            if flags["post"]:
                held.append(route)
                return
            row = {
                "id": seq["n"],
                "mmsi": body["mmsi"],
                "topic": body.get("topic"),
                "server": body.get("server"),
                "ship": {"name": _ship_name(body["mmsi"]), "mmsi": body["mmsi"]},
            }
            seq["n"] += 1
            watches[:] = [w for w in watches if not (w["mmsi"] == row["mmsi"] and w["topic"] == row["topic"])]
            watches.append(row)
            fulfill(route, {"watch": row, "ship": row["ship"]})
            return
        if req.method == "DELETE" and path.startswith("/api/watches/ship/"):
            mmsi = path.rsplit("/", 1)[-1]
            watches[:] = [w for w in watches if w["mmsi"] != mmsi]
            fulfill(route, {"ok": True})
            return
        if req.method == "DELETE" and path.startswith("/api/watches/"):
            wid = int(path.rsplit("/", 1)[-1])
            watches[:] = [w for w in watches if w["id"] != wid]
            fulfill(route, {"ok": True})
            return
        fulfill(route, {"detail": f"unmocked {req.method} {path}"}, 500)

    page.route("**/api/**", handle)
    page.route("**/health", handle)
    return flags, held, posts, watches


def _release(route, payload):
    route.fulfill(status=200, content_type="application/json", body=json.dumps(payload))


def _assert_clean(page):
    assert page._cw_errors == []


def _wait_held(page, held, n=1):
    for _ in range(80):
        if len(held) >= n:
            return
        page.wait_for_timeout(50)
    raise AssertionError(f"expected {n} held requests, saw {len(held)}")


def _release_all(held, payload):
    while held:
        _release(held.pop(0), payload)


VIEWS = [
    {"width": 390, "height": 844},
    {"width": 1280, "height": 800},
]


@pytest.mark.parametrize("viewport", VIEWS, ids=["phone", "desktop"])
def test_cancel_beats_slow_valiant_load(browser, site, viewport):
    page = _open(browser, site, viewport)
    _flags, held, posts, _watches = _bind(page, hold_state=VALIANT)
    page.goto(site, wait_until="domcontentloaded")
    _wait_held(page, held)
    page.locator("#pause").wait_for(state="visible")
    hit = page.evaluate(
        """() => {
          const b = document.getElementById('pause');
          const r = b.getBoundingClientRect();
          const el = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
          return el && el.id;
        }"""
    )
    assert hit == "pause"
    assert page.locator("#pause").inner_text() == "Cancel"
    page.locator("#pause").click()
    assert page.locator("#track-bar").is_hidden()
    assert page.locator("#watch-form").is_visible()
    _release_all(held, _state("Valiant Lady", VALIANT))
    page.wait_for_timeout(400)
    assert posts == []
    assert page.evaluate("localStorage.getItem('cw_tracking')") == "0"
    assert "cancelled" in page.locator("#note").inner_text().lower()
    assert page.locator("#track-bar").is_hidden()
    _assert_clean(page)
    page.close()


@pytest.mark.parametrize("viewport", VIEWS, ids=["phone", "desktop"])
def test_cancel_beats_inflight_watch_post(browser, site, viewport):
    page = _open(browser, site, viewport)
    flags, held, posts, _watches = _bind(page, hold_post=True)
    page.goto(site, wait_until="domcontentloaded")
    _wait_held(page, held)
    assert posts and posts[0]["mmsi"] == VALIANT
    page.locator("#pause").click()
    flags["post"] = False
    _release(held.pop(0), {"watch": {"id": 1, "mmsi": VALIANT}, "ship": {"name": "Valiant Lady", "mmsi": VALIANT}})
    page.wait_for_timeout(400)
    assert page.evaluate("localStorage.getItem('cw_tracking')") == "0"
    assert page.locator("#track-bar").is_hidden()
    assert page.locator("#watch-form").is_visible()
    _assert_clean(page)
    page.close()


@pytest.mark.parametrize("viewport", VIEWS, ids=["phone", "desktop"])
def test_utopia_selection_beats_slow_valiant_load(browser, site, viewport):
    page = _open(browser, site, viewport)
    _flags, held, posts, _watches = _bind(page, hold_state=VALIANT)
    page.goto(site, wait_until="domcontentloaded")
    page.locator("#pause").wait_for(state="visible")
    _wait_held(page, held)
    box = page.locator("#q")
    box.click()
    box.fill("Utopia")
    row = page.locator("#results li", has_text="Utopia of the Seas")
    row.wait_for()
    hit = page.evaluate(
        """() => {
          const li = [...document.querySelectorAll('#results li')].find((el) => el.innerText.includes('Utopia'));
          const r = li.getBoundingClientRect();
          const el = document.elementFromPoint(r.left + 24, r.top + 16);
          return el ? el.tagName : '';
        }"""
    )
    assert hit in {"LI", "STRONG", "SPAN"}
    row.click()
    page.wait_for_function("() => localStorage.getItem('cw_mmsi') === '311001259'")
    for _ in range(40):
        if any(p["mmsi"] == UTOPIA for p in posts):
            break
        page.wait_for_timeout(50)
    # Late Valiant payload must not snap the field back or recreate that watch.
    _release_all(held, _state("Valiant Lady", VALIANT))
    page.wait_for_timeout(500)
    assert page.locator("#q").input_value() == "Utopia of the Seas"
    assert "Utopia" in page.locator("#track-label").inner_text()
    assert page.evaluate("localStorage.getItem('cw_name')") == "Utopia of the Seas"
    assert [p["mmsi"] for p in posts] == [UTOPIA]
    _assert_clean(page)
    page.close()


@pytest.mark.parametrize("viewport", VIEWS, ids=["phone", "desktop"])
def test_cancel_then_keep_tracking_utopia(browser, site, viewport):
    page = _open(browser, site, viewport)
    _flags, _held, posts, watches = _bind(page)
    page.goto(site, wait_until="domcontentloaded")
    page.locator("#track-label").wait_for(state="visible")
    page.wait_for_function("() => localStorage.getItem('cw_tracking') === '1'")
    page.locator("#pause").click()
    assert page.locator("#watch-form").is_visible()
    for _ in range(40):
        if not watches:
            break
        page.wait_for_timeout(50)
    assert watches == []
    page.locator("#q").fill("Utopia")
    page.locator("#results li", has_text="Utopia of the Seas").click()
    assert page.evaluate("localStorage.getItem('cw_mmsi')") == UTOPIA
    assert page.locator("#q").input_value() == "Utopia of the Seas"
    assert "Utopia" in page.locator("#status").inner_text()
    assert "Valiant" not in page.locator("#note").inner_text()
    page.locator("#track-label").wait_for(state="visible")
    assert "Utopia" in page.locator("#track-label").inner_text()
    assert posts[-1]["mmsi"] == UTOPIA
    assert [w["mmsi"] for w in watches] == [UTOPIA]
    _assert_clean(page)
    page.close()


def test_reopen_after_cancel_does_not_resume(browser, site):
    page = _open(browser, site, VIEWS[1], tracking="0")
    _flags, _held, posts, _watches = _bind(page)
    page.goto(site, wait_until="domcontentloaded")
    page.locator("#watch-form").wait_for(state="visible")
    page.wait_for_timeout(400)
    assert posts == []
    assert page.locator("#track-bar").is_hidden()
    assert page.evaluate("localStorage.getItem('cw_tracking')") == "0"
    _assert_clean(page)
    page.close()

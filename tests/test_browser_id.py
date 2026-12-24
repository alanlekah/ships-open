"""Browser checks for the anonymous browser id: a new visitor gets one, and the
"use on another device" link moves it. Every API call carries it.
"""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import urlparse

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright

STATIC = Path(__file__).resolve().parents[1] / "app" / "static"
NEW = "https://shipsopen.com"
UTOPIA = "311001259"
SHIP = {"name": "Utopia of the Seas", "mmsi": UTOPIA, "imo": "2", "line": "Royal Caribbean"}
STATE = {
    "name": SHIP["name"],
    "mmsi": UTOPIA,
    "status": "waiting_to_sail",
    "status_label": "Docked",
    "note": "",
    "lat": 25.77,
    "lon": -80.17,
    "path_predicted": [],
    "trail": [],
}


def _site(context, seen: list[dict]):
    """Serve the real static files and a fake API."""

    def handle(route):
        url = urlparse(route.request.url)
        path = url.path
        if url.hostname != "shipsopen.com":
            # Leaflet and map tiles: an empty answer is enough.
            body = "window.L=window.L||undefined;" if path.endswith(".js") else ""
            return route.fulfill(status=200, body=body)
        if path == "/":
            return route.fulfill(path=str(STATIC / "index.html"))
        if path.startswith("/static/"):
            return route.fulfill(path=str(STATIC / path.removeprefix("/static/")))
        seen.append({
            "host": url.hostname,
            "path": path,
            "method": route.request.method,
            "owner": route.request.headers.get("x-ships-open-id"),
            "body": route.request.post_data,
        })
        if path == "/api/ships":
            data = [SHIP]
        elif path.startswith("/api/state/"):
            data = STATE
        elif path == "/api/watches" and route.request.method == "POST":
            data = {"watch": {"id": 1, "mmsi": UTOPIA}, "ship": SHIP, "removed": []}
        elif path == "/api/watches":
            data = []
        elif path == "/health":
            data = {"ok": True, "has_key": True, "ais": "live", "cached": 1}
        else:
            data = {"ok": True}
        return route.fulfill(status=200, content_type="application/json", body=json.dumps(data))

    context.route("**/*", handle)


@pytest.fixture
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch()
        try:
            yield b
        finally:
            b.close()


def _leaflet_stub(context):
    # Leaflet comes from a CDN; a tiny stand-in keeps app.js running offline.
    context.add_init_script(
        """
        (() => {
          const chain = new Proxy(function () {}, {
            get: (t, k) => (k === "_map" ? null : chain),
            apply: () => chain,
          });
          Object.defineProperty(window, "L", { value: chain, writable: false });
        })();
        """
    )


def test_a_new_visitor_gets_an_id_and_a_ready_made_topic(browser):
    seen: list[dict] = []
    context = browser.new_context()
    _leaflet_stub(context)
    _site(context, seen)
    page = context.new_page()
    page.goto(NEW + "/")
    page.wait_for_function("() => localStorage.getItem('so_uid')")

    uid = page.evaluate("() => localStorage.getItem('so_uid')")
    placeholder = page.get_attribute("#topic", "placeholder")
    assert placeholder.startswith("shipsopen-") and len(placeholder) == 20
    assert page.get_attribute("#ntfy-link", "href") == f"https://ntfy.sh/{placeholder}"
    assert seen and all(r["owner"] == uid for r in seen)
    # Looking at ships saves nothing until they press Track.
    assert not [r for r in seen if r["method"] == "POST"]
    context.close()


def test_the_another_device_link_moves_the_id(browser):
    seen: list[dict] = []
    context = browser.new_context()
    _leaflet_stub(context)
    _site(context, seen)
    page = context.new_page()
    uid = "phone-id-0123456789abcdefgh"
    page.goto(f"{NEW}/#id={uid}")
    page.wait_for_function("() => location.hash === ''")

    assert page.evaluate("() => localStorage.getItem('so_uid')") == uid
    page.wait_for_function("() => document.querySelector('#watches').textContent.length > 0")
    assert seen and all(r["owner"] == uid for r in seen)
    context.close()

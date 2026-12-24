"""AIS via aisstream.io. Key stays on the server.

aisstream's FiltersShipMMSI subscription is a no-op on this key (connects,
sends SubscriptionConfirmation, then silence). We subscribe by cruise-region
bboxes and keep only catalog / watched MMSIs client-side.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from collections.abc import Callable

from app.catalog import AIS_MMSI_LIMIT

log = logging.getLogger("shipsopen.ais")

WS_URL = "wss://stream.aisstream.io/v0/stream"

# Where casino ships actually sail. World bbox + MMSI filter does not deliver.
CRUISE_BOXES = [
    [[43.5, -68.2], [46.2, -64.4]],    # Bay of Fundy / Saint John
    [[8.0, -98.0], [33.0, -59.0]],     # Caribbean / Gulf / Florida / Bahamas
    [[24.0, -82.0], [48.0, -60.0]],    # US East Coast / Canada
    [[15.0, -130.0], [50.0, -110.0]],  # US West / Mexico
    [[47.0, -170.0], [72.0, -120.0]],  # Alaska
    [[30.0, -10.0], [46.0, 37.0]],     # Mediterranean
    [[46.0, -12.0], [72.0, 32.0]],     # North Europe / UK
    [[12.0, -30.0], [33.0, -12.0]],    # Canaries
    [[25.0, -70.0], [50.0, -8.0]],     # North Atlantic
    [[-48.0, 110.0], [-10.0, 180.0]],  # Australia / NZ
    [[0.0, 95.0], [46.0, 145.0]],      # East / SE Asia
    [[-40.0, -60.0], [12.0, -32.0]],   # South America east
    [[12.0, 32.0], [31.0, 45.0]],      # Red Sea / Suez
    [[18.0, 47.0], [31.0, 60.0]],      # Arabian Gulf
    [[40.0, 27.0], [47.0, 42.0]],      # Black Sea
]


class AisClient:
    def __init__(
        self,
        on_fix: Callable[..., None],
        on_destination: Callable[[str, str], None] | None = None,
    ):
        self.on_fix = on_fix
        self.on_destination = on_destination
        self.mmsis: list[str] = []
        self._want: set[str] = set()
        self.status = "idle"
        self.last_error = ""
        self.fix_count = 0
        self.msg_count = 0
        self.last_fix_mmsi = ""
        self.last_msg_type = ""

    @property
    def api_key(self) -> str:
        return os.environ.get("AISSTREAM_API_KEY", "").strip()

    def set_mmsis(self, mmsis: list[str]) -> None:
        cleaned = []
        for m in mmsis:
            m = str(m).strip()
            if m and m not in cleaned:
                cleaned.append(m)
        self.mmsis = cleaned[:AIS_MMSI_LIMIT]
        self._want = set(self.mmsis)

    def subscription_body(self) -> dict:
        return {
            "APIKey": self.api_key,
            "BoundingBoxes": CRUISE_BOXES,
            "FilterMessageTypes": ["PositionReport"],
        }

    async def run_forever(self) -> None:
        if not self.api_key:
            self.status = "no_key"
            log.warning("AISSTREAM_API_KEY missing — live AIS off")
            while True:
                if self.api_key:
                    break
                await asyncio.sleep(5)
        while True:
            try:
                await self._session()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.status = "error"
                self.last_error = str(exc)[:200]
                log.info("ais reconnect: %s", exc)
                await asyncio.sleep(5)

    async def _session(self) -> None:
        import websockets

        self.status = "connecting"
        async with websockets.connect(
            WS_URL,
            ping_interval=20,
            ping_timeout=20,
            close_timeout=5,
        ) as ws:
            await ws.send(json.dumps(self.subscription_body()))
            self.status = "live"
            self.last_error = ""
            while True:
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=20)
                except TimeoutError:
                    continue
                self._handle(raw)

    def _handle(self, raw) -> None:
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8", "replace")
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            return
        self.msg_count += 1
        self.last_msg_type = str(msg.get("MessageType") or msg.get("error") or list(msg.keys())[:6])
        if "error" in msg:
            self.status = "error"
            self.last_error = str(msg["error"])[:200]
            log.warning("aisstream error: %s", msg["error"])
            return
        message = msg.get("Message") or {}
        meta = msg.get("MetaData") or msg.get("Metadata") or {}
        body = message.get("PositionReport") or message.get("StandardClassBPositionReport")
        if not body and not meta:
            return

        def _coord(*vals, limit: float):
            for v in vals:
                if v is None or v == "":
                    continue
                try:
                    f = float(v)
                except (TypeError, ValueError):
                    continue
                if abs(f) <= limit:
                    return f
            return None

        try:
            mmsi = str((body or {}).get("UserID") or meta.get("MMSI") or "")
        except (TypeError, ValueError):
            mmsi = ""
        if not mmsi:
            return
        if self._want and mmsi not in self._want:
            return
        lat = _coord((body or {}).get("Latitude"), meta.get("latitude"), meta.get("Latitude"), limit=90)
        lon = _coord((body or {}).get("Longitude"), meta.get("longitude"), meta.get("Longitude"), limit=180)
        if lat is None or lon is None:
            return
        sog = (body or {}).get("Sog")
        cog = (body or {}).get("Cog")
        nav = (body or {}).get("NavigationalStatus")
        try:
            sog_f = None if sog is None else float(sog)
            cog_f = None if cog is None else float(cog)
        except (TypeError, ValueError):
            sog_f, cog_f = None, None
        try:
            nav_i = None if nav is None else int(nav)
        except (TypeError, ValueError):
            nav_i = None
        if sog_f is not None and sog_f > 80:
            sog_f = None
        self.fix_count += 1
        self.last_fix_mmsi = mmsi
        self.on_fix(mmsi, lat, lon, sog_f, cog_f, nav_i)

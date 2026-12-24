"""Recompute ETAs and fire ntfy on the interesting transitions."""

from __future__ import annotations

import logging
import time

from app import ntfy
from app.geo import LandIndex, nm_between
from app.port_routes import route_from_text
from app.ports import find_port
from app.predict import Prediction, predict
from app.store import Store

log = logging.getLogger("shipsopen.worker")

HOT_TTL_S = 30 * 60
_hot: dict[str, float] = {}


def touch(mmsi: str) -> None:
    _hot[str(mmsi)] = time.time()


def hot_mmsis() -> list[str]:
    now = time.time()
    dead = [m for m, ts in _hot.items() if now - ts > HOT_TTL_S]
    for m in dead:
        _hot.pop(m, None)
    return list(_hot)


SILENT_TAGS = {"waiting", "outside"}
# Only a lost location may break through Do Not Disturb.
URGENT_TAGS = {"lost"}
REAL_SOURCES = {"ais"}
LOST_AFTER_S = 15 * 60
MILESTONES = (90, 60, 45, 30, 15)
MILESTONE_TAGS = {f"t{m}" for m in MILESTONES}
PROGRESS_TAGS = {"moving", "eta"} | MILESTONE_TAGS
# After "coming in", the swing onto the pier can point away from the port pin.
# Seen in Nassau: a ship passed the pin, turned east to its berth at 1-3 kt and
# got "is moving" plus a countdown. Within this distance of the port its AIS is
# still bound for, that is berthing, not a sailaway. A ship leaving for another
# port still counts as moving.
BERTHING_NM = 1.5
REVISION_DROP_MIN = 15.0
REVISION_GAP_S = 8 * 60
CATCHUP_GAP_S = 90
SAILAWAY_RESET_S = 3 * 3600
# A position can sit still for 5-15 min between updates while the ship steams
# on. Only a ship that stays put this long is really alongside.
DOCK_SETTLE_S = 20 * 60
# The same alert again inside this window is a duplicate, never news.
REPEAT_COOLDOWN_S = 3 * 60
VOYAGE_TAGS = {"arriving", "open", "outside", "still_closed"} | PROGRESS_TAGS
_docked_since: dict[int, float] = {}
# A push that failed both ways waits before the next try instead of going out
# again every tick.
NTFY_RETRY_MIN_S = 30.0
NTFY_RETRY_MAX_S = 600.0
_ntfy_retry: dict[int, tuple[float, float]] = {}  # watch id -> (next try, last delay)


def ntfy_wait(watch_id: int, now: float) -> bool:
    """True while a failed push for this watch is still backing off."""
    entry = _ntfy_retry.get(watch_id)
    return entry is not None and now < entry[0]


def ntfy_failed(watch_id: int, now: float) -> float:
    """Back off 30 s, doubling to 10 min. Returns the delay."""
    entry = _ntfy_retry.get(watch_id)
    delay = NTFY_RETRY_MIN_S if entry is None else min(entry[1] * 2, NTFY_RETRY_MAX_S)
    _ntfy_retry[watch_id] = (now + delay, delay)
    return delay


def _lowest_crossed(prev_eta: float | None, eta: float) -> int | None:
    if prev_eta is None:
        return None
    hit = None
    for m in MILESTONES:
        if eta <= m < prev_eta:
            hit = m
    return hit


def _berthing(pred: Prediction) -> bool:
    """True when the ship is still alongside the port it is bound for.

    Reads the last leg of the AIS destination ("BSCOC>BSNAS" is Nassau):
    next_port goes blank once the ship is inside that harbor.
    """
    lat, lon = getattr(pred, "lat", None), getattr(pred, "lon", None)
    if lat is None or lon is None:
        return False
    dest = (getattr(pred, "destination", None) or "").split(">")[-1]
    for text in (dest, getattr(pred, "next_port", None)):
        port = find_port(text)
        if port is not None and nm_between((lat, lon), port.point) <= BERTHING_NM:
            return True
    return False


def _next_tag(
    prev: str | None,
    pred: Prediction,
    last_eta: float | None = None,
    last_at: float | None = None,
    now: float | None = None,
) -> str | None:
    st = pred.status
    if st == "arriving":
        if prev in MILESTONE_TAGS or prev == "eta":
            return None
        return None if prev == "arriving" else "arriving"
    if st == "waiting_to_sail":
        return None if prev == "waiting" else "waiting"
    if st in {"open", "open_exception"}:
        # Offshore on the way in is the arrival we already announced.
        if prev == "arriving" and getattr(pred, "inbound", False):
            return None
        if prev in {None, "outside"}:
            return None if prev == "outside" else "outside"
        if prev == "open":
            return None
        return "open"
    if st not in {"underway_closed", "open_soon"}:
        return None
    if prev == "arriving" and getattr(pred, "inbound", None) is not False:
        # The last cables to the pier: inside the pin radius direction goes
        # unknown. Leaving after a stop re-arms through "waiting" instead.
        return None
    if prev == "arriving" and _berthing(pred):
        return None
    if prev in {None, "idle", "waiting", "arriving"}:
        return "moving"
    now = time.time() if now is None else now
    if prev == "still_closed":
        prev = "moving"
    if prev == "open" and not getattr(pred, "inbound", False):
        dist = getattr(pred, "dist_to_land_nm", None)
        # Offshore flicker around the opening line is not the casino closing.
        if dist is None or dist >= 1.0:
            return None
        age = None if last_at is None else now - last_at
        if age is None or age < SAILAWAY_RESET_S:
            return "still_closed"
    if prev in {"open", "outside"}:
        # At-sea "open" then landfall at the next port is arrival, not a new sailaway.
        # A real port stop re-arms through "waiting"; skipping it needs proof
        # they're leaving. Unknown direction near land is the arrival
        # (seen in Puerto Plata: "is moving" while docking).
        if getattr(pred, "inbound", None) is not False:
            return None
        age = None if last_at is None else now - last_at
        if age is not None and age >= SAILAWAY_RESET_S:
            return "moving"
    eta = pred.eta_min
    if eta is None or prev not in PROGRESS_TAGS:
        return None
    crossed = _lowest_crossed(last_eta, eta)
    if crossed is not None:
        tag = f"t{crossed}"
        if prev != tag:
            return tag
    age = None if last_at is None else now - last_at
    if last_eta is None and prev == "moving" and age is not None and age >= CATCHUP_GAP_S:
        return "eta"
    if last_eta is not None and (eta - last_eta) >= REVISION_DROP_MIN:
        return "eta"
    if last_eta is not None and (last_eta - eta) >= REVISION_DROP_MIN:
        if age is None or age >= REVISION_GAP_S:
            return "eta"
    return None


def _fmt_eta(pred: Prediction) -> str:
    if pred.eta_min is None:
        return "calculating"
    clock = getattr(pred, "eta_local", None)
    if clock:
        return f"~{pred.eta_min:.0f} min ({clock})"
    return f"~{pred.eta_min:.0f} min"


def _eta_body(pred: Prediction) -> str:
    route = pred.route_name or "the fairway"
    if pred.remaining_nm is None:
        nmbit = "distance updating"
    else:
        nmbit = f"{pred.remaining_nm:.1f} nm left"
    sogbit = f", {pred.sog:.0f} kt" if pred.sog is not None else ""
    assume = ""
    if pred.sog is not None and pred.assume_channel_kt is not None and pred.sog + 0.8 < pred.assume_channel_kt:
        assume = f" ETA models acceleration from {pred.sog:.0f} toward {pred.assume_channel_kt:.0f} kt."
        if (
            pred.sea_nm
            and pred.sea_nm > 0.1
            and pred.assume_sea_kt
            and abs(pred.assume_sea_kt - pred.assume_channel_kt) > 0.5
        ):
            assume += f" Later sea leg: ~{pred.assume_sea_kt:.0f} kt."
    return (
        f"Casino and shops still closed. {_fmt_eta(pred)} via {route} ({nmbit}{sogbit})."
        f"{assume}"
    )


def _message(tag: str, pred: Prediction) -> tuple[str, str, str]:
    ship = pred.name
    eta = _fmt_eta(pred)
    if tag == "arriving":
        route = getattr(pred, "route_name", None) or "the fairway"
        return (
            f"{ship} is coming in",
            f"Moving in via {route}, not leaving. Casino and shops stay closed. "
            "You'll get a ping when they head out.",
            "ship",
        )
    if tag == "moving":
        return (f"{ship} is moving", _eta_body(pred), "ship")
    if tag == "eta":
        return (f"{ship}: ETA updated - {eta}", _eta_body(pred), "hourglass")
    if tag in MILESTONE_TAGS:
        return (f"{ship}: casino & shops in {eta}", _eta_body(pred), "hourglass")
    if tag == "still_closed":
        return (
            f"{ship}: casino & shops not open yet",
            "Earlier open call was too soon. " + _eta_body(pred),
            "no_entry",
        )
    if tag == "lost":
        return (
            f"{ship}: no location",
            "Can't get a position from AIS. "
            "Sailaway alerts are paused until a real fix comes in.",
            "warning",
        )
    return (
        f"{ship}: casino & shops should be open",
        pred.note,
        "slot_machine",
    )


def fix_is_live(pos: dict | None, now: float | None = None) -> bool:
    """True only for a recent position that came from a tracker, not a guess."""
    if not pos or pos.get("lat") is None:
        return False
    if (pos.get("source") or "") not in REAL_SOURCES:
        return False
    now = time.time() if now is None else now
    try:
        age = now - float(pos.get("ts") or 0)
    except (TypeError, ValueError):
        return False
    return 0 <= age <= LOST_AFTER_S


def track_tag(prev: str | None, pred: Prediction, live: bool, **kw) -> str | None:
    """Casino alerts need a live fix. A dark watch sends one 'no location' text."""
    if not live:
        return None if prev == "lost" else "lost"
    if prev == "lost":
        # Docked stays quiet. Underway or already open announces from the real fix.
        prev = "waiting"
    return _next_tag(prev, pred, **kw)


def settle_tag(watch_id: int, prev: str | None, tag: str | None, now: float) -> str | None:
    """Hold a mid-voyage 'waiting' until the ship has really stopped.

    Committing 'waiting' re-arms the watch for the next sailaway, so a frozen
    tracker pin between updates must not count as docking.
    """
    if tag != "waiting" or prev not in VOYAGE_TAGS:
        _docked_since.pop(watch_id, None)
        return tag
    since = _docked_since.setdefault(watch_id, now)
    if now - since < DOCK_SETTLE_S:
        return None
    _docked_since.pop(watch_id, None)
    return tag


def is_repeat(tag: str, sent: dict[str, float], now: float) -> bool:
    """True when this is an alert they just got.

    Never the same alert twice in a row (ETA revisions excepted), and nothing
    again inside the short per-alert cooldown. A real stop at the berth clears
    `sent` for the next sailaway.
    """
    if not sent:
        return False
    at = sent.get(tag)
    if at is not None and now - at < REPEAT_COOLDOWN_S:
        return True
    last = max(sent, key=lambda k: sent[k])
    return tag == last and tag != "eta"


def prediction_for(store: Store, land: LandIndex, mmsi: str) -> Prediction:
    pos = store.position(mmsi)
    assumed = store.assumed(mmsi)
    lat = lon = sog = cog = None
    age = None
    nav_status = None
    destination = None
    source = None
    if pos and pos.get("lat") is not None:
        lat, lon = pos["lat"], pos["lon"]
        sog, cog = pos.get("sog"), pos.get("cog")
        age = time.time() - (pos.get("ts") or time.time())
        nav_status = pos.get("nav_status")
        destination = pos.get("destination")
        source = pos.get("source")
    prefer = assumed or route_from_text(destination, lat, lon)
    return predict(
        mmsi,
        land,
        lat,
        lon,
        sog=sog,
        cog=cog,
        ais_age_s=age,
        prefer_route_id=prefer,
        nav_status=nav_status,
        destination=destination,
        fix_source=source,
    )


def tick(store: Store, land: LandIndex) -> None:
    mmsis = sorted(set(store.watched_mmsis()) | set(hot_mmsis()))
    for mmsi in mmsis:
        pred = prediction_for(store, land, mmsi)
        live = fix_is_live(store.position(mmsi))
        now = time.time()
        for watch in store.watches_for(mmsi):
            state = store.alert_state(watch["id"])
            tag = track_tag(
                state["tag"],
                pred,
                live,
                last_eta=state["eta"],
                last_at=state["at"],
                now=now,
            )
            tag = settle_tag(watch["id"], state["tag"], tag, now)
            if not tag:
                continue
            sent = None
            if tag == "waiting":
                # Really alongside: the next departure is a new sailaway.
                store.mark_sent(watch["id"], None)
            elif tag in SILENT_TAGS:
                pass
            elif is_repeat(tag, state["sent"], now):
                log.info("ntfy skipped repeat tag=%s mmsi=%s", tag, pred.mmsi)
            elif ntfy_wait(watch["id"], now):
                # Still backing off; the tag stays open so the next try sends the current state.
                continue
            else:
                title, body, tags = _message(tag, pred)
                try:
                    ntfy.publish(
                        watch["topic"],
                        title,
                        body,
                        server=watch["server"],
                        urgent=tag in URGENT_TAGS,
                        tags=tags,
                    )
                    log.info(
                        "ntfy tag=%s mmsi=%s title=%s",
                        tag,
                        pred.mmsi,
                        title,
                    )
                except Exception as exc:
                    delay = ntfy_failed(watch["id"], now)
                    log.warning("ntfy failed watch=%s: %s (next try in %.0fs)", watch["id"], exc, delay)
                    continue
                _ntfy_retry.pop(watch["id"], None)
                sent = tag
            store.set_alert_tag(watch["id"], pred.status, tag, eta=pred.eta_min)
            if sent:
                store.mark_sent(watch["id"], sent)

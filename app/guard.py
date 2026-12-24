"""Anonymous browser ids and the limits that keep a public site from spamming ntfy.

Ships Open has no accounts. Each browser makes a random id, keeps it in
localStorage and sends it as X-Ships-Open-Id. Watches belong to that id.

Every alert goes out from one server through a free service, so strangers must
not be able to make it send much. The limits below are examples: set your own.
"""

from __future__ import annotations

import hmac
import os
import re
import threading
import time
from collections import deque

from fastapi import Header, HTTPException

OWNER_HEADER = "X-Ships-Open-Id"
OWNER_RE = re.compile(r"^[A-Za-z0-9_-]{22,64}$")

# One phone usually follows one ship; a couple more covers a family on two ships.
MAX_WATCHES_PER_OWNER = 3
# All watches on the box. Past this the site says it is full instead of sending more.
MAX_WATCHES_TOTAL = 150

_lock = threading.Lock()
_hits: dict[str, deque[float]] = {}


def owner_id(value: str | None) -> str | None:
    """The caller's id if it is well formed, else None."""
    value = (value or "").strip()
    return value if OWNER_RE.match(value) else None


def optional_owner(x_ships_open_id: str | None = Header(default=None)) -> str | None:
    return owner_id(x_ships_open_id)


def require_owner(x_ships_open_id: str | None = Header(default=None)) -> str:
    owner = owner_id(x_ships_open_id)
    if owner is None:
        raise HTTPException(400, "Reload the page: this browser has no Ships Open id yet.")
    return owner


def allow(key: str, limit: int, window_s: float, now: float | None = None) -> bool:
    """Sliding-window limit. True and counted if under `limit` hits in `window_s`."""
    now = time.monotonic() if now is None else now
    with _lock:
        q = _hits.setdefault(key, deque())
        while q and now - q[0] >= window_s:
            q.popleft()
        if len(q) >= limit:
            return False
        q.append(now)
        if len(_hits) > 50_000:
            for k in [k for k, v in _hits.items() if not v]:
                _hits.pop(k, None)
        return True


def check(rules: list[tuple[str, int, float]]) -> None:
    """Every (key, limit, window) must pass, or 429 with nothing counted past the first miss."""
    for key, limit, window_s in rules:
        if not allow(key, limit, window_s):
            raise HTTPException(429, "Too many requests. Try again in a few minutes.")


def reset() -> None:
    with _lock:
        _hits.clear()


def admin_ok(token: str | None) -> bool:
    """Ship-wide settings (the assumed route) need SHIPSOPEN_ADMIN_TOKEN."""
    want = os.environ.get("SHIPSOPEN_ADMIN_TOKEN", "").strip()
    if not want or not token:
        return False
    return hmac.compare_digest(want, token.strip())

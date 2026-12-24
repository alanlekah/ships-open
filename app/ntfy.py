"""Push to ntfy.sh. Topics only — no accounts."""

from __future__ import annotations

import os
import re

import httpx

TOPIC_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
ALLOWED_SERVERS = {
    "https://ntfy.sh",
}
DEFAULT_SERVER = "https://ntfy.sh"
# ntfy 4 (high) and 5 (max) break through Do Not Disturb. Nobody wants a
# countdown at 3 am, so alerts stay at the default priority.
MAX_PRIORITY = 3
# The one exception: tracking has stopped working.
URGENT_PRIORITY = 5


def normalize_server(server: str | None) -> str:
    raw = (server or DEFAULT_SERVER).strip().rstrip("/")
    if raw in ALLOWED_SERVERS:
        return raw
    raise ValueError("ntfy server must be ntfy.sh")


def normalize_topic(topic: str) -> str:
    topic = (topic or "").strip()
    if topic.startswith("http://") or topic.startswith("https://"):
        raise ValueError("paste the topic name only, not a URL")
    if not TOPIC_RE.match(topic):
        raise ValueError("topic must be 1-64 letters, numbers, _ or -")
    return topic


def priority_header(priority: int = MAX_PRIORITY, urgent: bool = False) -> str:
    """Default or lower, unless the caller marks the alert urgent."""
    if urgent:
        return str(URGENT_PRIORITY)
    return str(max(1, min(priority, MAX_PRIORITY)))


def publish(
    topic: str,
    title: str,
    message: str,
    server: str | None = None,
    priority: int = MAX_PRIORITY,
    urgent: bool = False,
    tags: str = "slot_machine",
    timeout: float = 8.0,
) -> None:
    server = normalize_server(server)
    topic = normalize_topic(topic)
    url = f"{server}/{topic}"
    headers = {
        "Title": title[:120].encode("ascii", "replace").decode("ascii"),
        "Priority": priority_header(priority, urgent),
        "Tags": tags,
        "Markdown": "yes",
    }
    body = message.encode("utf-8")
    relay = os.environ.get("NTFY_RELAY_URL", "").strip().rstrip("/")
    try:
        r = httpx.post(
            url, content=body, headers=headers, timeout=httpx.Timeout(timeout, connect=5.0)
        )
    except httpx.TransportError:
        # If this host cannot reach ntfy.sh, an optional relay on another host may.
        if not relay:
            raise
        r = httpx.post(f"{relay}/{topic}", content=body, headers=headers, timeout=timeout)
    else:
        # Rate-limited or failing: one copy via the relay, not a retry at ntfy.sh.
        if relay and (r.status_code == 429 or r.status_code >= 500):
            r = httpx.post(f"{relay}/{topic}", content=body, headers=headers, timeout=timeout)
    r.raise_for_status()

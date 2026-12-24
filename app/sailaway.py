"""Typical cruise sailaway is afternoon local time at the berth."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

ROUTE_TZ = {
    "miami": "America/New_York",
    "everglades": "America/New_York",
    "canaveral": "America/New_York",
    "tampa": "America/New_York",
    "galveston": "America/Chicago",
    "new_orleans": "America/Chicago",
    "cape_liberty": "America/New_York",
    "brooklyn": "America/New_York",
    "manhattan": "America/New_York",
    "san_juan": "America/Puerto_Rico",
    "nassau": "America/Nassau",
    "barcelona": "Europe/Madrid",
    "civitavecchia": "Europe/Rome",
    "southampton": "Europe/London",
    "seattle": "America/Los_Angeles",
}

# City names in the zone id read as ports. Florida sailaways are Eastern, not New York.
_TZ_LABEL = {
    "America/New_York": "Eastern",
    "America/Chicago": "Central",
    "America/Puerto_Rico": "Atlantic",
    "America/Nassau": "Eastern",
    "Europe/Madrid": "Spain",
    "Europe/Rome": "Italy",
    "Europe/London": "UK",
    "America/Los_Angeles": "Pacific",
}

TYPICAL_HOUR = 16
# Used only when a voyage has no departure time. Late enough that a 4pm
# guess does not open the casino while they are still ashore.
FALLBACK_SAILAWAY_HOUR = 17


def fallback_sailaway_time(tz_name: str, now: datetime) -> datetime | None:
    """Today's 5pm local, once that hour has been reached. None before it."""
    tz = ZoneInfo(tz_name or "America/New_York")
    local = now.astimezone(tz)
    if local.hour < FALLBACK_SAILAWAY_HOUR:
        return None
    candidate = local.replace(
        hour=FALLBACK_SAILAWAY_HOUR, minute=0, second=0, microsecond=0
    )
    return candidate.astimezone(timezone.utc)


def estimate_move(
    route_id: str | None,
    lon: float | None,
    now: datetime | None = None,
) -> tuple[float | None, str]:
    """Minutes until typical 4pm sailaway, or None if we're past that window."""
    tz_name = ROUTE_TZ.get(route_id or "")
    if tz_name:
        tz = ZoneInfo(tz_name)
        now_local = datetime.now(tz) if now is None else now.astimezone(tz)
        label = _TZ_LABEL.get(tz_name) or tz_name.split("/")[-1].replace("_", " ")
    else:
        hours = int(round((lon or 0) / 15.0))
        hours = max(-12, min(14, hours))
        now_utc = datetime.now(ZoneInfo("UTC")) if now is None else now.astimezone(ZoneInfo("UTC"))
        now_local = now_utc + timedelta(hours=hours)
        label = f"UTC{hours:+d}"

    candidate = now_local.replace(hour=TYPICAL_HOUR, minute=0, second=0, microsecond=0)
    if now_local.hour >= 21:
        candidate += timedelta(days=1)
    clock = candidate.strftime("%I:%M %p").lstrip("0")
    if now_local >= candidate:
        return None, (
            f"past typical 4pm {label} sailaway — still docked. "
            "ntfy fires when AIS speed hits 1 kt, even if nav status still says at anchor."
        )
    mins = round((candidate - now_local).total_seconds() / 60.0, 0)
    return mins, f"typical sailaway ~{clock} {label}. ~{int(mins)} min if they leave on time."

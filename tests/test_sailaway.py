from datetime import datetime
from zoneinfo import ZoneInfo

from app.sailaway import estimate_move


def test_typical_afternoon_sailaway():
    now = datetime(2026, 9, 18, 12, 0, tzinfo=ZoneInfo("America/New_York"))
    mins, label = estimate_move("miami", -80.17, now=now)
    assert mins == 240
    assert "4:00" in label
    assert "Eastern" in label
    assert "New York" not in label


def test_past_sailaway_window():
    now = datetime(2026, 9, 18, 17, 0, tzinfo=ZoneInfo("America/New_York"))
    mins, label = estimate_move("miami", -80.17, now=now)
    assert mins is None
    assert "past typical" in label

"""Patrol scheduler: starts and stops BotChay according to the user's schedule.

Each schedule row is a time window on chosen days, e.g. Mon/Wed/Fri 06:00-08:00.
A window may cross midnight (e.g. 22:00-02:00); it then belongs to the day it starts.

The scheduler only acts when the window CHANGES (entering or leaving), so a
manual Start/Stop from the dashboard is not immediately overridden.
"""
import json
import threading
import time
from datetime import datetime, timedelta

from . import db
from .config import SCHEDULER_INTERVAL_S

DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def window_contains(sched: dict, now: datetime) -> bool:
    days = json.loads(sched["days"]) if isinstance(sched["days"], str) else sched["days"]
    start, end = _minutes(sched["start_time"]), _minutes(sched["end_time"])
    cur = now.hour * 60 + now.minute
    today, yesterday = now.weekday(), (now.weekday() - 1) % 7
    if start < end:                               # normal window
        return today in days and start <= cur < end
    # crosses midnight: evening part today, or morning part from yesterday's window
    return (today in days and cur >= start) or (yesterday in days and cur < end)


def active_schedule(now: datetime | None = None):
    """Return the enabled schedule covering `now`, or None."""
    now = now or datetime.now()
    for s in db.query("SELECT * FROM schedules WHERE enabled = 1"):
        if window_contains(s, now):
            return s
    return None


def next_start(now: datetime | None = None):
    """Next time any enabled schedule begins (searches 8 days ahead)."""
    now = now or datetime.now()
    best = None
    for s in db.query("SELECT * FROM schedules WHERE enabled = 1"):
        days = json.loads(s["days"])
        h, m = map(int, s["start_time"].split(":"))
        for offset in range(8):
            d = now + timedelta(days=offset)
            cand = d.replace(hour=h, minute=m, second=0, microsecond=0)
            if d.weekday() in days and cand > now:
                if best is None or cand < best:
                    best = cand
                break
    return best


class Scheduler:
    def __init__(self, bridge):
        self.bridge = bridge
        self.in_window = False
        self.current = None

    def start(self):
        threading.Thread(target=self._loop, daemon=True).start()

    def info(self) -> dict:
        nxt = next_start()
        return {
            "enabled": db.get_settings().get("schedule_enabled", True),
            "in_window": self.in_window,
            "current_window": (
                f"{self.current['start_time']}-{self.current['end_time']}" if self.current else None
            ),
            "next_start": nxt.isoformat(timespec="minutes") if nxt else None,
        }

    def tick(self, now: datetime | None = None):
        enabled = db.get_settings().get("schedule_enabled", True)
        sched = active_schedule(now) if enabled else None
        inside = sched is not None
        if inside and not self.in_window:
            self.bridge.start_patrol()
            db.log_event("patrol_start", f"schedule {sched['start_time']}-{sched['end_time']}")
        elif not inside and self.in_window:
            self.bridge.home()
            db.log_event("patrol_stop", "schedule window ended - returning home")
        self.in_window, self.current = inside, sched

    def _loop(self):
        while True:
            try:
                self.tick()
            except Exception as e:
                db.log_event("error", f"scheduler: {e}")
            time.sleep(SCHEDULER_INTERVAL_S)

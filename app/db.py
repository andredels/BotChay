"""SQLite storage: detections, spray events, schedules, settings, event log."""
import json
import sqlite3
import threading
from datetime import datetime

from .config import DB_PATH, DEFAULT_SETTINGS

_lock = threading.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS detections (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          TEXT NOT NULL,
    zone        INTEGER,
    confidence  REAL NOT NULL,
    bbox        TEXT,              -- JSON [x1,y1,x2,y2]
    image       TEXT,              -- filename in snapshots/
    sprayed     INTEGER NOT NULL DEFAULT 0,
    skip_reason TEXT               -- e.g. 'cooldown', 'low_confidence'
);
CREATE TABLE IF NOT EXISTS schedules (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    days       TEXT NOT NULL,      -- JSON list, 0=Mon ... 6=Sun
    start_time TEXT NOT NULL,      -- 'HH:MM'
    end_time   TEXT NOT NULL,
    enabled    INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL            -- JSON
);
CREATE TABLE IF NOT EXISTS events (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    ts      TEXT NOT NULL,
    kind    TEXT NOT NULL,         -- patrol_start, patrol_stop, spray, error, ...
    message TEXT
);
"""


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


_conn = connect()


def init():
    with _lock:
        _conn.executescript(SCHEMA)
        for k, v in DEFAULT_SETTINGS.items():
            _conn.execute(
                "INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)",
                (k, json.dumps(v)),
            )
        _conn.commit()


def query(sql, params=()):
    with _lock:
        return [dict(r) for r in _conn.execute(sql, params).fetchall()]


def execute(sql, params=()):
    with _lock:
        cur = _conn.execute(sql, params)
        _conn.commit()
        return cur.lastrowid


# ---- settings -------------------------------------------------------------
def get_settings() -> dict:
    return {r["key"]: json.loads(r["value"]) for r in query("SELECT * FROM settings")}


def update_settings(changes: dict):
    for k, v in changes.items():
        execute(
            "INSERT INTO settings(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (k, json.dumps(v)),
        )


# ---- events ---------------------------------------------------------------
def log_event(kind: str, message: str = ""):
    execute("INSERT INTO events(ts, kind, message) VALUES (?, ?, ?)", (now_iso(), kind, message))

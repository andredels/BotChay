"""BotChay web app - backend API + dashboard.

Run:  uvicorn app.main:app --reload
Dashboard: http://127.0.0.1:8000
API docs:  http://127.0.0.1:8000/docs
"""
import json
import re
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from . import db, detections
from .bridge import make_bridge
from .config import BRIDGE_MODE, LIVE_FRAME_PATH, SERIAL_BAUD, SERIAL_PORT, SNAPSHOT_DIR
from .scheduler import Scheduler

STATIC_DIR = Path(__file__).parent / "static"

app = FastAPI(title="BotChay API", version="0.2.0")

db.init()
bridge = make_bridge(BRIDGE_MODE, SERIAL_PORT, SERIAL_BAUD)
scheduler = Scheduler(bridge)
scheduler.start()

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
app.mount("/snapshots", StaticFiles(directory=SNAPSHOT_DIR), name="snapshots")


@app.get("/", include_in_schema=False)
def dashboard():
    return FileResponse(STATIC_DIR / "index.html")


# ---- status & manual control ---------------------------------------------
@app.get("/api/status")
def get_status():
    """Current rover state (from the ESP32, or the mock rover) + schedule info."""
    return {"mode": BRIDGE_MODE, **bridge.status.as_dict(), "schedule": scheduler.info()}


class ControlRequest(BaseModel):
    action: str  # start | stop | home | spray_test


@app.post("/api/control")
def control(req: ControlRequest):
    settings = db.get_settings()
    actions = {
        "start": bridge.start_patrol,
        "stop": bridge.stop,
        "home": bridge.home,
        "spray_test": lambda: bridge.spray(settings["spray_duration_ms"]),
    }
    if req.action not in actions:
        raise HTTPException(400, f"Unknown action. Use one of: {list(actions)}")
    actions[req.action]()
    db.log_event(req.action, "manual control")
    return {"ok": True, "status": bridge.status.as_dict()}


# ---- settings -------------------------------------------------------------
@app.get("/api/settings")
def get_settings():
    return db.get_settings()


@app.put("/api/settings")
def put_settings(changes: dict):
    current = db.get_settings()
    bad = set(changes) - set(current)
    if bad:
        raise HTTPException(400, f"Unknown setting(s): {sorted(bad)}")
    for k, v in changes.items():   # keep the same type as the default
        if isinstance(current[k], bool) and not isinstance(v, bool):
            raise HTTPException(400, f"{k} must be true/false")
        if isinstance(current[k], (int, float)) and not isinstance(current[k], bool):
            if not isinstance(v, (int, float)) or isinstance(v, bool) or v < 0:
                raise HTTPException(400, f"{k} must be a non-negative number")
    db.update_settings(changes)
    db.log_event("settings", json.dumps(changes))
    return db.get_settings()


# ---- schedules ------------------------------------------------------------
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class ScheduleIn(BaseModel):
    days: list[int] = Field(..., description="0=Mon ... 6=Sun")
    start_time: str = Field(..., examples=["06:00"])
    end_time: str = Field(..., examples=["08:00"])
    enabled: bool = True

    @field_validator("days")
    @classmethod
    def _days(cls, v):
        if not v or any(d not in range(7) for d in v):
            raise ValueError("days must be a non-empty list of 0-6")
        return sorted(set(v))

    @field_validator("start_time", "end_time")
    @classmethod
    def _time(cls, v):
        if not TIME_RE.match(v):
            raise ValueError("time must be HH:MM (24-hour)")
        return v


def _sched_out(row):
    return {**row, "days": json.loads(row["days"]), "enabled": bool(row["enabled"])}


@app.get("/api/schedules")
def list_schedules():
    return [_sched_out(r) for r in db.query("SELECT * FROM schedules ORDER BY start_time")]


@app.post("/api/schedules")
def create_schedule(s: ScheduleIn):
    if s.start_time == s.end_time:
        raise HTTPException(400, "start and end time cannot be the same")
    sid = db.execute(
        "INSERT INTO schedules(days, start_time, end_time, enabled) VALUES (?, ?, ?, ?)",
        (json.dumps(s.days), s.start_time, s.end_time, int(s.enabled)),
    )
    db.log_event("schedule", f"added {s.start_time}-{s.end_time}")
    return _sched_out(db.query("SELECT * FROM schedules WHERE id = ?", (sid,))[0])


@app.put("/api/schedules/{sid}")
def update_schedule(sid: int, s: ScheduleIn):
    if s.start_time == s.end_time:
        raise HTTPException(400, "start and end time cannot be the same")
    if not db.query("SELECT id FROM schedules WHERE id = ?", (sid,)):
        raise HTTPException(404, "schedule not found")
    db.execute(
        "UPDATE schedules SET days = ?, start_time = ?, end_time = ?, enabled = ? WHERE id = ?",
        (json.dumps(s.days), s.start_time, s.end_time, int(s.enabled), sid),
    )
    return _sched_out(db.query("SELECT * FROM schedules WHERE id = ?", (sid,))[0])


@app.delete("/api/schedules/{sid}")
def delete_schedule(sid: int):
    if not db.query("SELECT id FROM schedules WHERE id = ?", (sid,)):
        raise HTTPException(404, "schedule not found")
    db.execute("DELETE FROM schedules WHERE id = ?", (sid,))
    db.log_event("schedule", f"deleted schedule {sid}")
    return {"ok": True}


# ---- detections -----------------------------------------------------------
class DetectionIn(BaseModel):
    confidence: float = Field(..., ge=0, le=1)
    zone: int | None = Field(None, description="Defaults to the rover's current zone")
    bbox: list[float] | None = Field(None, description="[x1, y1, x2, y2] in pixels")
    image_b64: str | None = Field(None, description="Optional JPEG snapshot, base64")


@app.post("/api/detections")
def post_detection(d: DetectionIn):
    """Called by the YOLOv8n detector for every armyworm it finds.
    Returns whether BotChay sprayed, or why it skipped."""
    return detections.handle_detection(bridge, d.confidence, d.zone, d.bbox, d.image_b64)


@app.get("/api/detections")
def list_detections(limit: int = 50):
    rows = db.query("SELECT * FROM detections ORDER BY id DESC LIMIT ?", (limit,))
    for r in rows:
        r["bbox"] = json.loads(r["bbox"]) if r["bbox"] else None
        r["sprayed"] = bool(r["sprayed"])
        r["image_url"] = f"/snapshots/{r['image']}" if r["image"] else None
    return rows


@app.get("/api/detections/summary")
def detection_summary():
    """Today's totals for the dashboard."""
    return detections.summary()


@app.get("/api/zones")
def zones():
    """Per-zone cooldown status."""
    return detections.zones_overview()


# ---- live view & events ---------------------------------------------------
@app.get("/api/live.jpg")
def live_frame():
    """Latest annotated frame written by the detector (data/live.jpg)."""
    if not LIVE_FRAME_PATH.exists():
        raise HTTPException(404, "no live frame yet")
    return FileResponse(LIVE_FRAME_PATH, headers={"Cache-Control": "no-store"})


@app.get("/api/events")
def get_events(limit: int = 50):
    return db.query("SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,))

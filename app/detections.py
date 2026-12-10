"""Detection handling: decide whether to spray, enforce the per-zone cooldown,
and record every detection for the evaluation chapter.

Flow for each detection sent by the YOLOv8n detector:
  1. confidence below threshold   -> log only (skip_reason = 'low_confidence')
  2. auto spray turned off        -> log only (skip_reason = 'auto_spray_off')
  3. zone sprayed < cooldown ago  -> log only (skip_reason = 'cooldown')
  4. otherwise                    -> PAUSE rover, SPRAY, RESUME, log sprayed = 1
"""
import base64
import json
import threading
import time
from datetime import datetime, timedelta

from . import db
from .config import SNAPSHOT_DIR

_spray_lock = threading.Lock()


def last_spray(zone: int):
    rows = db.query(
        "SELECT ts FROM detections WHERE zone = ? AND sprayed = 1 ORDER BY id DESC LIMIT 1",
        (zone,),
    )
    return datetime.fromisoformat(rows[0]["ts"]) if rows else None


def cooldown_remaining(zone: int, minutes: float, now: datetime | None = None) -> int:
    """Seconds left before this zone may be sprayed again (0 = ready)."""
    now = now or datetime.now()
    last = last_spray(zone)
    if last is None:
        return 0
    left = (last + timedelta(minutes=minutes) - now).total_seconds()
    return max(0, int(left))


def zones_overview() -> list[dict]:
    s = db.get_settings()
    out = []
    for z in range(1, int(s["num_zones"]) + 1):
        last = last_spray(z)
        count = db.query(
            "SELECT COUNT(*) AS n FROM detections WHERE zone = ? AND date(ts) = date('now','localtime')",
            (z,),
        )[0]["n"]
        out.append({
            "zone": z,
            "last_spray": last.isoformat(timespec="seconds") if last else None,
            "cooldown_remaining_s": cooldown_remaining(z, s["cooldown_minutes"]),
            "detections_today": count,
        })
    return out


def _save_image(image_b64: str | None) -> str | None:
    if not image_b64:
        return None
    if "," in image_b64[:64]:          # strip 'data:image/jpeg;base64,' prefix
        image_b64 = image_b64.split(",", 1)[1]
    name = datetime.now().strftime("%Y%m%d_%H%M%S_%f") + ".jpg"
    (SNAPSHOT_DIR / name).write_bytes(base64.b64decode(image_b64))
    return name


def handle_detection(bridge, confidence: float, zone: int | None = None,
                     bbox: list | None = None, image_b64: str | None = None) -> dict:
    s = db.get_settings()
    zone = zone if zone is not None else bridge.status.zone
    t0 = time.perf_counter()

    reason = None
    remaining = 0
    if confidence < s["confidence_threshold"]:
        reason = "low_confidence"
    elif not s["auto_spray"]:
        reason = "auto_spray_off"
    else:
        remaining = cooldown_remaining(zone, s["cooldown_minutes"])
        if remaining > 0:
            reason = "cooldown"

    spray = reason is None and _spray_lock.acquire(blocking=False)
    if reason is None and not spray:
        reason = "busy_spraying"

    image = _save_image(image_b64)
    det_id = db.execute(
        "INSERT INTO detections(ts, zone, confidence, bbox, image, sprayed, skip_reason) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (db.now_iso(), zone, confidence, json.dumps(bbox) if bbox else None,
         image, int(spray), reason),
    )

    if spray:
        ms = int(s["spray_duration_ms"])
        if not bridge.halted:              # only pause a rover that is moving
            bridge.pause()
        bridge.spray(ms)
        db.log_event("spray", f"zone {zone}, conf {confidence:.2f}, {ms} ms")

        def _finish():
            try:
                time.sleep(ms / 1000 + 0.3)
                if not bridge.halted:      # user/schedule didn't stop it meanwhile
                    bridge.resume()
            finally:
                _spray_lock.release()

        threading.Thread(target=_finish, daemon=True).start()

    return {
        "id": det_id,
        "zone": zone,
        "spray": spray,
        "skip_reason": reason,
        "cooldown_remaining_s": remaining,
        "decision_ms": round((time.perf_counter() - t0) * 1000, 1),
    }


def summary() -> dict:
    row = db.query(
        "SELECT COUNT(*) AS total, COALESCE(SUM(sprayed),0) AS sprayed, "
        "COALESCE(SUM(skip_reason = 'cooldown'),0) AS cooldown_skips, "
        "AVG(confidence) AS avg_conf "
        "FROM detections WHERE date(ts) = date('now','localtime')"
    )[0]
    row["avg_conf"] = round(row["avg_conf"], 2) if row["avg_conf"] is not None else None
    return row

"""BotChay web app configuration.

Everything here can be overridden with environment variables, so the same code
runs on your laptop (mock mode) and on the Radxa Zero 3W (real UART).
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("BOTCHAY_DATA_DIR", BASE_DIR / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)

DB_PATH = DATA_DIR / "botchay.db"
SNAPSHOT_DIR = DATA_DIR / "snapshots"          # saved detection images
SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
LIVE_FRAME_PATH = DATA_DIR / "live.jpg"        # detector overwrites this ~1x/sec

# "mock" = no hardware, simulated rover. "serial" = real ESP32 over UART.
BRIDGE_MODE = os.getenv("BOTCHAY_BRIDGE", "mock")
SERIAL_PORT = os.getenv("BOTCHAY_SERIAL_PORT", "/dev/ttyS3")
SERIAL_BAUD = int(os.getenv("BOTCHAY_SERIAL_BAUD", "115200"))

# Defaults written to the settings table on first run (editable from the UI).
DEFAULT_SETTINGS = {
    "cooldown_minutes": 15,       # per plant zone
    "spray_duration_ms": 1500,
    "confidence_threshold": 0.50,
    "auto_spray": True,           # if False, detections are only logged
    "num_zones": 6,
    "schedule_enabled": True,     # if False, patrol only starts manually
}

SCHEDULER_INTERVAL_S = 15         # how often the scheduler checks the clock

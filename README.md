# BotChay Web App

Dashboard and control API for BotChay. It runs on the Radxa Zero 3W, and you open it from a phone or laptop on the same Wi-Fi.

## Setup (Windows, run once)
```powershell
cd C:\Users\Andre\Documents\GitHub\BotChay
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
```
On the Radxa (Linux), use `python3 -m venv venv` and `source venv/bin/activate` instead.

## Run
**Window 1: server**
```powershell
venv\Scripts\activate
uvicorn app.main:app --reload
```
- Dashboard: http://127.0.0.1:8000
- API docs (for testing): http://127.0.0.1:8000/docs

**Window 2: fake detector (optional, until the real camera and model are ready)**
```powershell
venv\Scripts\activate
python scripts/fake_detector.py
```
It sends fake armyworm detections and drawn camera frames so you can watch the dashboard react.

## Features
| Tab | What it does |
|---|---|
| Dashboard | Rover state, zone, battery, tank, manual controls, live view, today's totals, per-zone cooldown |
| Detections | Every detection with snapshot, confidence and result (sprayed / cooldown / low confidence) |
| Schedule | Patrol windows (days + start/end). BotChay starts when a window opens and returns home when it closes |
| Settings | Cooldown minutes, spray duration, confidence threshold, number of zones, auto-spray on/off |
| Activity | Log of patrol starts/stops, sprays, setting changes and errors |

## How a detection is handled (`app/detections.py`)
1. Confidence below threshold: logged only
2. Auto-spray off: logged only
3. Zone sprayed less than the cooldown ago (default 15 min): logged, skipped
4. Otherwise: PAUSE rover, SPRAY for 1.5 s, RESUME, logged as sprayed

## Files
| File | Purpose |
|---|---|
| `app/main.py` | API endpoints + serves the dashboard |
| `app/config.py` | Mock or real ESP32, serial port, default settings |
| `app/db.py` | SQLite tables: detections, schedules, settings, events |
| `app/bridge.py` | ESP32 UART protocol, real serial bridge, mock rover |
| `app/scheduler.py` | Starts and stops patrols from the schedule |
| `app/detections.py` | Spray decision + cooldown logic |
| `app/static/` | Dashboard (HTML, CSS, JS) |
| `scripts/fake_detector.py` | Stand-in for the YOLOv8n detector |
| `data/` | Database, snapshots and live frame, created automatically. Not committed to git. |

## API used by the real detector (step 6)
`POST /api/detections`
```json
{"confidence": 0.87, "bbox": [x1, y1, x2, y2], "image_b64": "<jpeg base64>"}
```
The zone is optional; it defaults to the rover's current zone. The response says whether BotChay sprayed.
The detector should also overwrite `data/live.jpg` about once per second for the live view.

## Switching to the real ESP32 (on the Radxa)
```bash
export BOTCHAY_BRIDGE=serial
export BOTCHAY_SERIAL_PORT=/dev/ttyS3   # check which UART you wired
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

## Roadmap
- [x] Step 1: Backend + mock rover
- [x] Step 2: Schedule editor + scheduler
- [x] Step 3: Detection log + cooldown logic + fake detector
- [x] Step 4: Dashboard UI
- [ ] Step 5: Real UART to ESP32 (needs hardware + firmware)
- [ ] Step 6: Connect YOLOv8n detector (needs Radxa + trained model)

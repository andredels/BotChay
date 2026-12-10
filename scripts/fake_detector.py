"""Fake YOLOv8n detector for testing without the camera or model.

It does what the real detector will do later:
  * sends armyworm detections to POST /api/detections
  * keeps data/live.jpg updated so the dashboard's live view shows something

Run it in a SECOND PowerShell window while the server is running:
    venv\\Scripts\\activate
    python scripts/fake_detector.py            # one detection every ~6 s
    python scripts/fake_detector.py --every 3  # faster
"""
import argparse
import base64
import io
import json
import random
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
LIVE = ROOT / "data" / "live.jpg"


def make_frame(with_worm: bool, conf: float):
    """Draw a cartoon pechay leaf, optionally with a boxed 'armyworm'."""
    img = Image.new("RGB", (640, 480), (92, 64, 51))          # soil
    d = ImageDraw.Draw(img)
    for _ in range(4):                                         # leaves
        x, y = random.randint(60, 420), random.randint(40, 260)
        d.ellipse([x, y, x + 200, y + 170], fill=(76, 160, 70), outline=(40, 110, 40), width=3)
        d.line([x + 100, y + 10, x + 100, y + 165], fill=(200, 230, 190), width=4)
    bbox = None
    if with_worm:
        x, y = random.randint(120, 460), random.randint(100, 360)
        d.rounded_rectangle([x, y, x + 70, y + 18], radius=9, fill=(70, 55, 35))
        for i in range(6):
            d.ellipse([x + 6 + i * 10, y + 5, x + 10 + i * 10, y + 9], fill=(230, 200, 60))
        bbox = [x - 8, y - 8, x + 78, y + 26]
        d.rectangle(bbox, outline=(255, 60, 60), width=3)
        d.text((bbox[0], bbox[1] - 14), f"armyworm {conf:.2f}", fill=(255, 255, 255))
    d.text((10, 10), datetime.now().strftime("%H:%M:%S") + "  FAKE CAMERA", fill=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=80)
    return buf.getvalue(), bbox


def post(url, payload):
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", default="http://127.0.0.1:8000")
    ap.add_argument("--every", type=float, default=6, help="seconds between detections")
    args = ap.parse_args()

    LIVE.parent.mkdir(exist_ok=True)
    print(f"Fake detector sending to {args.server}  (Ctrl+C to stop)")
    last_det = 0.0
    while True:
        due = time.time() - last_det >= args.every
        conf = round(random.uniform(0.35, 0.95), 2)
        jpg, bbox = make_frame(due, conf)
        LIVE.write_bytes(jpg)                     # live view refresh
        if due:
            last_det = time.time()
            try:
                res = post(f"{args.server}/api/detections", {
                    "confidence": conf,
                    "bbox": bbox,
                    "image_b64": base64.b64encode(jpg).decode(),
                })
                verdict = "SPRAY" if res["spray"] else f"skip ({res['skip_reason']})"
                print(f"zone {res['zone']}  conf {conf:.2f}  ->  {verdict}")
            except Exception as e:
                print("Could not reach the server - is uvicorn running?", e, file=sys.stderr)
        time.sleep(1)


if __name__ == "__main__":
    main()

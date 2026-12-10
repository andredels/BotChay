"""Link between the web app and the ESP32 motor/spray controller.

UART protocol (newline-terminated ASCII, 115200 baud) -- implement the same
commands in the ESP32 firmware:

  Radxa -> ESP32
    START            begin autonomous patrol
    STOP             stop motors, hold position
    PAUSE            stop for a detection (patrol resumes on RESUME)
    RESUME           continue patrol after a spray
    SPRAY <ms>       run the pump for <ms> milliseconds
    HOME             drive back to the dock/start point
    PING             ESP32 replies with a STAT line

  ESP32 -> Radxa (send about once per second, and after every command)
    STAT state=<IDLE|PATROL|PAUSED|SPRAYING|HOMING|ERROR> zone=<n> batt=<volts> tank=<0-100>
    ACK <command>
    ERR <message>
"""
import random
import threading
import time

from . import db


class RoverState:
    def __init__(self):
        self.state = "IDLE"
        self.zone = 0
        self.battery_v = None
        self.tank_pct = None
        self.connected = False
        self.last_seen = None

    def as_dict(self):
        return {
            "state": self.state,
            "zone": self.zone,
            "battery_v": self.battery_v,
            "tank_pct": self.tank_pct,
            "connected": self.connected,
            "last_seen": self.last_seen,
        }


class BaseBridge:
    def __init__(self):
        self.status = RoverState()
        # True after Stop/Home, so an automatic RESUME after spraying
        # never restarts a rover the user (or schedule) has stopped.
        self.halted = True

    def send(self, line: str):
        raise NotImplementedError

    # Convenience wrappers
    def start_patrol(self):
        self.halted = False
        self.send("START")

    def stop(self):
        self.halted = True
        self.send("STOP")

    def pause(self):
        self.send("PAUSE")

    def resume(self):
        self.send("RESUME")

    def spray(self, ms: int):
        self.send(f"SPRAY {int(ms)}")

    def home(self):
        self.halted = True
        self.send("HOME")

    def _parse(self, line: str):
        line = line.strip()
        if line.startswith("STAT"):
            for part in line.split()[1:]:
                if "=" not in part:
                    continue
                k, v = part.split("=", 1)
                if k == "state":
                    self.status.state = v
                elif k == "zone":
                    self.status.zone = int(v)
                elif k == "batt":
                    self.status.battery_v = float(v)
                elif k == "tank":
                    self.status.tank_pct = int(v)
            self.status.connected = True
            self.status.last_seen = db.now_iso()
        elif line.startswith("ERR"):
            db.log_event("error", line[4:])


class SerialBridge(BaseBridge):
    """Real ESP32 over UART (Radxa Zero 3W)."""

    def __init__(self, port: str, baud: int):
        super().__init__()
        import serial  # pyserial

        self.ser = serial.Serial(port, baud, timeout=1)
        self._wlock = threading.Lock()
        threading.Thread(target=self._reader, daemon=True).start()
        self.send("PING")

    def send(self, line: str):
        with self._wlock:
            self.ser.write((line + "\n").encode())

    def _reader(self):
        while True:
            try:
                raw = self.ser.readline()
                if raw:
                    self._parse(raw.decode(errors="ignore"))
                elif self.status.last_seen is None:
                    self.status.connected = False
            except Exception as e:  # keep the reader alive
                self.status.connected = False
                db.log_event("error", f"serial: {e}")
                time.sleep(2)


class MockBridge(BaseBridge):
    """Fake rover for developing the UI without hardware."""

    def __init__(self):
        super().__init__()
        self.status.connected = True
        self.status.battery_v = 12.4
        self.status.tank_pct = 100
        self._resume_state = "IDLE"
        threading.Thread(target=self._sim, daemon=True).start()

    def send(self, line: str):
        cmd, *args = line.split()
        s = self.status
        if cmd == "START":
            s.state = "PATROL"
            s.zone = s.zone or 1          # leave the dock into zone 1
        elif cmd == "STOP":
            s.state = "IDLE"
        elif cmd == "PAUSE":
            self._resume_state, s.state = s.state, "PAUSED"
        elif cmd == "RESUME":
            s.state = "PATROL" if self._resume_state == "PATROL" else "IDLE"
        elif cmd == "HOME":
            s.state = "HOMING"
        elif cmd == "SPRAY":
            ms = int(args[0]) if args else 1500
            prev = s.state
            s.state = "SPRAYING"
            s.tank_pct = max(0, (s.tank_pct or 0) - 1)

            def _done():
                time.sleep(ms / 1000)
                if s.state == "SPRAYING":
                    s.state = prev

            threading.Thread(target=_done, daemon=True).start()
        s.last_seen = db.now_iso()

    def _sim(self):
        tick = 0
        while True:
            time.sleep(1)
            tick += 1
            s = self.status
            s.last_seen = db.now_iso()
            if s.state == "PATROL":
                s.battery_v = round(max(10.5, s.battery_v - 0.001), 3)
                if tick % 8 == 0:
                    s.zone = (s.zone % 6) + 1
            elif s.state == "HOMING" and tick % 5 == 0:
                s.state, s.zone = "IDLE", 0


def make_bridge(mode: str, port: str, baud: int) -> BaseBridge:
    if mode == "serial":
        return SerialBridge(port, baud)
    return MockBridge()


def fake_confidence() -> float:
    return round(random.uniform(0.35, 0.95), 2)

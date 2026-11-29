#!/usr/bin/env python3
"""Pi-local Arm Studio gateway. Never opens I2C; no remote access."""
import json
import os
import socket
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PORT = int(os.environ.get("IRIS_STUDIO_PORT", "8080"))
CONTROLLER_PORT = int(os.environ.get("IRIS_PI_PORT", "8766"))
ORIGIN = f"http://127.0.0.1:{PORT}"
TOKEN = secrets.token_urlsafe(32)
PAGE = Path(__file__).resolve().parents[1] / "files/iris_arm_studio.html"
LOCK = threading.Lock()

def request(command):
    with socket.create_connection(("127.0.0.1", CONTROLLER_PORT), timeout=2.5) as sock:
        with sock.makefile("rwb") as stream:
            stream.write((json.dumps(command) + "\n").encode())
            stream.flush()
            line = stream.readline(4097)
            if not line or len(line) > 4096 or not line.endswith(b"\n"):
                raise ConnectionError("No valid controller response; execution unknown.")
            return json.loads(line)

class Handler(BaseHTTPRequestHandler):
    def send_data(self, code, data, mime="application/json"):
        raw = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(raw)

    def valid_host(self):
        return self.headers.get("Host") == f"127.0.0.1:{PORT}"

    def do_GET(self):
        if not self.valid_host():
            return self.send_data(403, {"error": "Use the exact loopback address."})
        if self.path in ("/", "/iris_arm_studio.html"):
            return self.send_data(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        if self.path == "/api/status":
            try:
                return self.send_data(200, {"controller": request({"command": "PING"}), "session": TOKEN})
            except Exception as exc:
                return self.send_data(503, {"error": str(exc)})
        self.send_data(404, {"error": "Not found"})

    def do_POST(self):
        if not self.valid_host() or self.headers.get("Origin") != ORIGIN or self.headers.get("X-Studio-Session") != TOKEN:
            return self.send_data(403, {"error": "Local session required."})
        if self.path not in ("/api/jog", "/api/stop"):
            return self.send_data(404, {"error": "Not found"})
        try:
            if self.path == "/api/stop":
                result = request({"command": "STOP"})
                return self.send_data(200, result)
            size = int(self.headers.get("Content-Length", "0"))
            if not 1 <= size <= 256 or self.headers.get("Content-Type") != "application/json":
                raise ValueError("Invalid request body.")
            data = json.loads(self.rfile.read(size))
            pulse = data["pulse_us"]
            channel = data["channel"]
            if type(channel) is not int or channel not in (0, 1, 2, 3) or type(pulse) is not int or not (1525 if channel == 1 else 1475) <= pulse <= (1575 if channel == 1 else 1525) or pulse%5:
                raise ValueError("Only selected CH0–CH3 reference ±25 us in 5 us steps is supported.")
            with LOCK:
                status = request({"command": "PING"})
                if not (status.get("hardware_enabled") is True and status.get("calibration_mode") is True and status.get("coordinated_motion_enabled") is False and status.get("stop_latched") is False and status.get("calibration_channel") == channel):
                    raise PermissionError("Controller is not explicitly configured for this joint.")
                result = request({"command": "CALIBRATION_JOG", "channel": channel, "pulse_us": pulse})
            return self.send_data(400 if result.get("status") == "rejected" else 200, result)
        except (ValueError, KeyError, TypeError, PermissionError) as exc:
            return self.send_data(400, {"error": str(exc)})
        except Exception as exc:
            return self.send_data(503, {"error": str(exc), "execution_unknown": True})

if __name__ == "__main__":
    print(f"Arm Studio: {ORIGIN} (local only; controller owns all PWM)")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()

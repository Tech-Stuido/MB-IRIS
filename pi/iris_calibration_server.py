#!/usr/bin/env python3
"""Local-only web calibration panel for IRIS wrist pitch on Raspberry Pi.

Open http://127.0.0.1:8767 on the Pi itself. This panel only exposes CH2,
and only within the temporary 1475-1525 us jog window in servo_calibration.json.
It talks to the existing Pi PCA9685 controller over loopback TCP.
"""
from __future__ import annotations

import json
import os
import socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

HOST = "127.0.0.1"  # Deliberately not exposed to the LAN.
PORT = int(os.environ.get("IRIS_CALIBRATION_UI_PORT", "8767"))
CONTROLLER_HOST = "127.0.0.1"
CONTROLLER_PORT = int(os.environ.get("IRIS_PI_PORT", "8766"))
TOKEN = os.environ.get("IRIS_TOKEN", "")
CONFIG_PATH = Path(__file__).with_name("servo_calibration.json")
CHANNEL = 2

if not TOKEN:
    raise RuntimeError("IRIS_TOKEN is required; use the same token configured for the Pi controller.")

with CONFIG_PATH.open("r", encoding="utf-8") as f:
    CONFIG = json.load(f)
CH2 = CONFIG["channels"]["2"]
JOG_MIN = int(CH2["jog_min_us"])
JOG_MAX = int(CH2["jog_max_us"])
if CH2.get("name") != "wrist_pitch_mg90s" or not 400 <= JOG_MIN < 1500 < JOG_MAX <= 2600:
    raise RuntimeError("CH2 calibration entry or temporary jog window is invalid.")


def controller_request(command: dict[str, Any]) -> dict[str, Any]:
    payload = {**command, "token": TOKEN}
    with socket.create_connection((CONTROLLER_HOST, CONTROLLER_PORT), timeout=2.5) as sock:
        stream = sock.makefile("rwb")
        stream.write((json.dumps(payload) + "\n").encode("utf-8"))
        stream.flush()
        line = stream.readline(4097)
    if not line or len(line) > 4096:
        raise RuntimeError("No valid response from the PCA9685 controller.")
    return json.loads(line.decode("utf-8"))


PAGE = r'''<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>MB IRIS — CH2 Wrist Calibration</title>
<style>
:root{color-scheme:dark;font-family:system-ui,sans-serif}body{margin:0;background:#101522;color:#f3f5fa}
main{max-width:620px;margin:24px auto;padding:22px}section{background:#1b2536;border:1px solid #34435b;border-radius:16px;padding:20px;margin:14px 0}
h1{font-size:1.5rem;margin:.2rem 0}.muted{color:#b9c4d5}.pulse{font-size:2.5rem;font-weight:700;text-align:center;margin:14px}
button{border:0;border-radius:10px;padding:13px 18px;font-size:1rem;font-weight:700;cursor:pointer;margin:5px}
.send{background:#55d6a4;color:#102018}.stop{background:#ff6565;color:#250909}.step{background:#344963;color:white}
button:disabled{opacity:.35;cursor:not-allowed}#status,#result{white-space:pre-wrap;line-height:1.55;overflow-wrap:anywhere}
.warning{color:#ffd38a}.row{display:flex;justify-content:center;flex-wrap:wrap}
</style></head><body><main>
<h1>MB IRIS — Wrist Up/Down</h1><p class="muted">Raspberry Pi calibration • PCA9685 CH2 • MG90S</p>
<section><b>Controller status</b><p id="status">Checking Pi controller…</p><button class="step" id="refresh">Refresh status</button></section>
<section><p class="warning"><b>Safety:</b> Keep the horn and linkage removed. Use the external 5V servo supply with common ground. Stop immediately if the servo buzzes, stalls, heats up, or behaves unexpectedly.</p>
<div class="pulse" id="value">1500 µs</div>
<div class="row"><button class="step" id="minus">−5 µs</button><button class="step" id="plus">+5 µs</button></div>
<p class="muted">Allowed temporary range: 1475–1525 µs. Each press changes the value only; it does not move the servo.</p>
<div class="row"><button class="send" id="send" disabled>Send pulse to CH2</button><button class="stop" id="stop" disabled>STOP</button></div>
</section>
<section><b>Last result</b><p id="result">No pulse sent yet.</p></section>
</main><script>
let pulse=1500,ready=false;
const $=id=>document.getElementById(id);
function show(){ $('value').textContent=pulse+' µs'; }
function change(delta){pulse=Math.max(1475,Math.min(1525,pulse+delta));show();}
$('minus').onclick=()=>change(-5);$('plus').onclick=()=>change(5);
async function status(){
 try{
  const r=await fetch('/api/status',{cache:'no-store'}),d=await r.json();
  const c=d.controller||{};
  ready=d.ok===true&&c.hardware_enabled===true&&c.calibration_mode===true&&c.stop_latched!==true;
  $('status').textContent='Pi controller: '+(d.ok?'CONNECTED':'NOT CONNECTED')+
   '\nHardware output: '+(c.hardware_enabled?'ON':'OFF / DRY RUN')+
   '\nCalibration mode: '+(c.calibration_mode?'ON':'OFF')+
   '\nSTOP latch: '+(c.stop_latched?'ACTIVE':'clear')+
   '\nCH2 jog: '+(ready?'READY':'LOCKED');
  $('send').disabled=!ready;$('stop').disabled=!d.ok||c.stop_latched===true;
 }catch(e){ready=false;$('status').textContent='Controller unavailable: '+e;$('send').disabled=true;$('stop').disabled=true;}
}
$('send').onclick=async()=>{
 $('send').disabled=true;
 try{const r=await fetch('/api/jog',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({pulse_us:pulse})});$('result').textContent=JSON.stringify(await r.json(),null,2);}
 catch(e){$('result').textContent='Request failed: '+e;}
 await status();
};
$('stop').onclick=async()=>{
 if(!confirm('Latch STOP? The controller will reject commands until it is deliberately restarted.'))return;
 try{const r=await fetch('/api/stop',{method:'POST'});$('result').textContent=JSON.stringify(await r.json(),null,2);}
 catch(e){$('result').textContent='STOP failed: '+e;}
 await status();
};
$('refresh').onclick=status;show();status();setInterval(status,2500);
</script></body></html>'''


class Handler(BaseHTTPRequestHandler):
    def send_json(self, code: int, data: dict[str, Any]) -> None:
        raw = json.dumps(data).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        if self.path == "/":
            raw = PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        elif self.path == "/api/status":
            try:
                result = controller_request({"command": "PING"})
                self.send_json(200, {"ok": result.get("status") == "ok", "controller": result})
            except Exception as exc:
                self.send_json(503, {"ok": False, "error": str(exc)})
        else:
            self.send_error(404)

    def do_POST(self) -> None:
        if self.path not in {"/api/jog", "/api/stop"}:
            self.send_error(404)
            return
        try:
            if self.path == "/api/stop":
                result = controller_request({"command": "STOP"})
            else:
                length = int(self.headers.get("Content-Length", "0"))
                if not 1 <= length <= 1024:
                    raise ValueError("Invalid request size.")
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                pulse = float(body["pulse_us"])
                if not 1475 <= pulse <= 1525 or (pulse - 1475) % 5 != 0:
                    raise ValueError("CH2 pulse must be 1475–1525 µs in 5 µs steps.")
                result = controller_request({"command": "CALIBRATION_JOG", "channel": CHANNEL, "pulse_us": pulse})
            self.send_json(200 if result.get("status") not in {"rejected"} else 400, result)
        except Exception as exc:
            self.send_json(400, {"status": "error", "error": str(exc)})

    def log_message(self, fmt: str, *args: Any) -> None:
        print("IRIS calibration UI:", fmt % args)


if __name__ == "__main__":
    print(f"IRIS CH2 calibration UI: http://{HOST}:{PORT}/")
    print("Local-only web interface. Hardware output remains controlled by Pi controller gates.")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()

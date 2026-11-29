#!/usr/bin/env python3
"""Local-only calibration panel for controller-selected CH0–CH3 over loopback TCP."""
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
CONFIG_PATH = Path(__file__).with_name("servo_calibration.json")
CHANNELS = {0: (1500, 1475, 1525), 1: (1550, 1525, 1575), 2: (1500, 1475, 1525), 3: (1500, 1475, 1525)}

with CONFIG_PATH.open("r", encoding="utf-8") as f:
    CONFIG = json.load(f)
CH2 = CONFIG["channels"]["2"]
JOG_MIN = int(CH2["jog_min_us"])
JOG_MAX = int(CH2["jog_max_us"])
if CH2.get("name") != "wrist_pitch_mg90s" or not 400 <= JOG_MIN < 1500 < JOG_MAX <= 2600:
    raise RuntimeError("CH2 calibration entry or temporary jog window is invalid.")


def controller_request(command: dict[str, Any]) -> dict[str, Any]:
    payload = command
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
<title>MB IRIS — Servo Calibration</title>
<style>
:root{color-scheme:dark;font-family:system-ui,sans-serif}body{margin:0;background:#101522;color:#f3f5fa}
main{max-width:620px;margin:24px auto;padding:22px}section{background:#1b2536;border:1px solid #34435b;border-radius:16px;padding:20px;margin:14px 0}
h1{font-size:1.5rem;margin:.2rem 0}.muted{color:#b9c4d5}.pulse{font-size:2.5rem;font-weight:700;text-align:center;margin:14px}
button{border:0;border-radius:10px;padding:13px 18px;font-size:1rem;font-weight:700;cursor:pointer;margin:5px}
.send{background:#55d6a4;color:#102018}.stop{background:#ff6565;color:#250909}.step{background:#344963;color:white}
button:disabled{opacity:.35;cursor:not-allowed}#status,#result{white-space:pre-wrap;line-height:1.55;overflow-wrap:anywhere}
.warning{color:#ffd38a}.row{display:flex;justify-content:center;flex-wrap:wrap}
</style></head><body><main>
<h1>MB IRIS — Servo Calibration</h1><p class="muted">Raspberry Pi calibration • PCA9685</p><section><label for="channel">Select servo channel</label><select id="channel" style="display:block;width:100%;padding:12px;margin-top:10px;font-size:1rem"><option value="0">CH0 — Gripper</option><option value="1">CH1 — Wrist rotation</option><option value="2" selected>CH2 — Wrist up/down</option><option value="3">CH3 — Elbow</option><option value="4" disabled>CH4 — Shoulder A (not commissioned)</option><option value="5" disabled>CH5 — Shoulder B (not commissioned)</option><option value="6" disabled>CH6 — Base (not commissioned)</option></select><p id="selectionHint" class="warning"></p></section>
<section><b>Controller status</b><p id="status">Checking Pi controller…</p><button class="step" id="refresh">Refresh status</button></section>
<section><p class="warning"><b>Safety:</b> Keep the horn and linkage removed. Use the external 5V servo supply with common ground. Stop immediately if the servo buzzes, stalls, heats up, or behaves unexpectedly.</p>
<div class="pulse" id="value">1500 µs</div><input id="slider" aria-label="Pulse width" type="range" min="1475" max="1525" step="5" value="1500" style="width:100%;accent-color:#55d6a4">
<div class="row"><button class="step" id="minus">−5 µs</button><button class="step" id="plus">+5 µs</button></div>
<p class="muted" id="rangeText"></p>
<div class="row"><button class="send" id="send" disabled>Send pulse</button><button class="stop" id="stop" disabled>STOP</button></div>
</section>
<section><b>Last result</b><p id="result">No pulse sent yet.</p></section>
</main><script>
let pulse=1500,ready=false,busy=false,uncertain=false,controller={},initialized=false;
const $=id=>document.getElementById(id);
const ranges={0:[1500,1475,1525],1:[1550,1525,1575],2:[1500,1475,1525],3:[1500,1475,1525]};
const selected=()=>Number($('channel').value);
function show(){
 const ch=selected(),[center,min,max]=ranges[ch];
 $('slider').min=min;$('slider').max=max;$('slider').value=pulse;
 $('value').textContent=pulse+' µs';
 $('rangeText').textContent='Temporary range: '+min+'–'+max+' µs. Slider previews a pulse; Send executes one command.';
 $('send').textContent='Send pulse to CH'+ch;
 const last=controller.last_jog_us;
 const valid=last==null?pulse===center:Math.abs(pulse-last)<=5;
 $('send').disabled=!ready||busy||uncertain||!valid;
 $('stop').disabled=busy||controller.status!=='ok'||controller.stop_latched===true;
 $('channel').disabled=busy;
 $('selectionHint').textContent=uncertain?'Execution uncertain. Cut servo power and inspect before reloading.':controller.calibration_channel!==ch?'Controller is set to CH'+(controller.calibration_channel??'?')+'. Switch off servo power and restart it with IRIS_CALIBRATION_CHANNEL='+ch+'.':!valid?'Start at the reference or select a pulse within 5 µs of the last acknowledgment.':'Selected channel matches the controller.';
}
function select(){const ch=selected();pulse=controller.calibration_channel===ch&&controller.last_jog_us!=null?controller.last_jog_us:ranges[ch][0];ready=controller.status==='ok'&&controller.hardware_enabled===true&&controller.calibration_mode===true&&controller.coordinated_motion_enabled===false&&controller.stop_latched===false&&controller.calibration_channel===ch;show();}
$('channel').onchange=select;
function change(delta){const [,min,max]=ranges[selected()];pulse=Math.max(min,Math.min(max,pulse+delta));show();}
$('minus').onclick=()=>change(-5);$('plus').onclick=()=>change(5);
$('slider').oninput=()=>{pulse=Number($('slider').value);show();};
async function status(){
 if(busy)return;
 try{
  const r=await fetch('/api/status',{cache:'no-store'}),d=await r.json();
  controller=d.controller||{};
  if(!initialized&&d.ok&&ranges[controller.calibration_channel]){$('channel').value=controller.calibration_channel;initialized=true;select();}
  ready=d.ok===true&&controller.hardware_enabled===true&&controller.calibration_mode===true&&controller.coordinated_motion_enabled===false&&controller.stop_latched===false&&controller.calibration_channel===selected();
  $('status').textContent='Pi controller: '+(d.ok?'CONNECTED':'NOT CONNECTED')+
   '\nHardware output: '+(controller.hardware_enabled?'ON':'OFF / DRY RUN')+
   '\nCalibration mode: '+(controller.calibration_mode?'ON':'OFF')+
   '\nActive channel: '+(controller.calibration_channel??'unknown')+
   '\nLast pulse: '+(controller.last_jog_us??'not initialized')+
   '\nSTOP latch: '+(controller.stop_latched?'ACTIVE':'clear')+
   '\nSelected jog: '+(ready?'READY':'LOCKED');
 }catch(e){ready=false;controller={};$('status').textContent='Controller unavailable: '+e;}show();
}
$('send').onclick=async()=>{
 if($('send').disabled)return;
 busy=true;show();
 try{const r=await fetch('/api/jog',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({channel:selected(),pulse_us:pulse})});const d=await r.json();$('result').textContent=JSON.stringify(d,null,2);if(d.execution_unknown)uncertain=true;}
 catch(e){uncertain=true;$('result').textContent='Execution unknown: '+e;}
 setTimeout(()=>{busy=false;status();},1100);
};
$('stop').onclick=async()=>{
 if(!confirm('Latch STOP? Last PWM is held; use physical power cutoff for emergencies.'))return;
 busy=true;show();
 try{const r=await fetch('/api/stop',{method:'POST'});$('result').textContent=JSON.stringify(await r.json(),null,2);}
 catch(e){uncertain=true;$('result').textContent='STOP unconfirmed: '+e;}
 finally{busy=false;await status();}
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
        if self.headers.get("Host") != f"127.0.0.1:{PORT}" or self.headers.get("Origin") != f"http://127.0.0.1:{PORT}":
            self.send_json(403, {"status": "error", "error": "Local browser origin required."})
            return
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
                channel, pulse = body["channel"], body["pulse_us"]
                if type(channel) is not int or channel not in CHANNELS or type(pulse) is not int:
                    raise ValueError("Unsupported channel or pulse.")
                center, lower, upper = CHANNELS[channel]
                if not lower <= pulse <= upper or pulse % 5:
                    raise ValueError("Pulse outside temporary calibration range.")
                status = controller_request({"command": "PING"})
                if not (status.get("status") == "ok" and status.get("hardware_enabled") is True
                        and status.get("calibration_mode") is True and status.get("stop_latched") is False
                        and status.get("coordinated_motion_enabled") is False and status.get("calibration_channel") == channel):
                    raise ValueError("Selected channel does not match controller or movement is locked.")
                last = status.get("last_jog_us")
                if (last is None and pulse != center) or (last is not None and abs(pulse - last) > 5):
                    raise ValueError("Start at reference; then use 5 us steps.")
                try:
                    result = controller_request({"command": "CALIBRATION_JOG", "channel": channel, "pulse_us": pulse})
                except Exception:
                    self.send_json(503, {"status": "error", "execution_unknown": True})
                    return
            self.send_json(200 if result.get("status") not in {"rejected"} else 400, result)
        except Exception as exc:
            self.send_json(400, {"status": "error", "error": str(exc)})

    def log_message(self, fmt: str, *args: Any) -> None:
        print("IRIS calibration UI:", fmt % args)


if __name__ == "__main__":
    print(f"IRIS servo calibration UI: http://{HOST}:{PORT}/")
    print("Local-only web interface. Hardware output remains controlled by Pi controller gates.")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()

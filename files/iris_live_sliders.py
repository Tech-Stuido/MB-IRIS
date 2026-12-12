#!/usr/bin/env python3
"""Live manual sliders for the existing IRIS Pi controller.
Run on Dell: python3 files/iris_live_sliders.py
Requires the existing, deliberately started Pi controller and SSH.
No hardware startup, calibration changes, or raw PWM commands.
"""
import http.server
import json
import math
import os
import secrets
import socket
import subprocess
import threading
import time
import webbrowser

TOKEN = secrets.token_urlsafe(32)
PORT = 18766
NAMES = ["gripper", "wrist_rotation", "wrist_pitch", "elbow", "shoulder", "shoulder", "base"]
LOCK = threading.Lock()
STOP = threading.Event()
LAST = 0.0

def request_pi(command):
    # Never retry a potentially executed movement.
    with socket.create_connection(("127.0.0.1", PORT), timeout=2) as sock:
        sock.settimeout(2)
        sock.sendall((json.dumps(command) + "\n").encode())
        with sock.makefile("rb") as reader:
            line = reader.readline(4097)
        if not line or len(line) > 4096:
            raise RuntimeError("Invalid controller reply")
        result = json.loads(line)
        if not isinstance(result, dict):
            raise RuntimeError("Invalid controller reply")
        return result

def limits(status):
    if STOP.is_set() or not (status.get("status") == "ok" and
        status.get("hardware_enabled") is True and
        status.get("full_arm_ready") is True and
        status.get("coordinated_motion_enabled") is True and
        status.get("calibration_mode") is False and
        status.get("stop_latched") is False):
        return {}
    raw = status.get("logical_limits") or {}
    out = {}
    for name in set(NAMES):
        pair = raw.get(name)
        if not isinstance(pair, list) or len(pair) != 2:
            return {}
        lo, hi = pair
        if not all(type(x) in (int, float) and math.isfinite(x) for x in pair) or not 0 <= lo < hi <= 90:
            return {}
        out[name] = pair
    return out

HTML = """<!doctype html><html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>IRIS Live Sliders</title><style>
body{font:16px system-ui;background:#101820;color:#edf3fa;max-width:620px;margin:24px auto;padding:0 16px}
.row{background:#1e2d3b;padding:14px;margin:10px 0;border-radius:10px}
label{display:flex;justify-content:space-between}input{width:100%;margin:12px 0;accent-color:#7fd3dd}
button{background:#a62d3c;color:white;border:0;padding:16px;border-radius:8px;font: bold 18px system-ui}
small{color:#c4d0da} #status{white-space:pre-wrap}
</style><h1>IRIS · CH0–CH6</h1><p id="status">Connecting…</p><div id="rows"></div>
<button id="stop">STOP — hold last targets</button>
<p><small>CH4 and CH5 move together. Targets are not measured positions. Keep arm clear and external power cutoff accessible. Opening this page sends no motion.</small></p>
<script>
const names=['Gripper','Wrist rotation','Wrist pitch','Elbow','Shoulder A','Shoulder B','Base rotation'];
const keys=['gripper','wrist_rotation','wrist_pitch','elbow','shoulder','shoulder','base'];
const rows=[], status=document.getElementById('status');
let ready=false, fault=false, busy=false, queued=null, currentLimits={};
for(let i=0;i<7;i++){
 const row=document.createElement('div');row.className='row';
 const label=document.createElement('label');label.textContent='CH'+i+' · '+names[i];
 const out=document.createElement('span');out.textContent='—';label.append(out);
 const slider=document.createElement('input');slider.type='range';slider.disabled=true;slider.step='any';
 slider.setAttribute('aria-label','CH'+i+' '+names[i]);row.append(label,slider);
 document.getElementById('rows').append(row);rows.push({slider,out});
 slider.addEventListener('input',()=>{
  if(!ready||fault)return;
  const angle=Number(slider.value);out.textContent=angle.toFixed(1)+'° target';
  if(i===4||i===5){const other=rows[i===4?5:4];other.slider.value=angle;other.out.textContent=out.textContent;}
  queued={channel:i,angle};
 });
}
async function api(path,data){
 const options={method:data?'POST':'GET',headers:{'X-IRIS-Token':'__TOKEN__','Content-Type':'application/json'},signal:AbortSignal.timeout(5000)};
 if(data)options.body=JSON.stringify(data);
 const r=await fetch(path,options), d=await r.json();
 if(!r.ok||d.error)throw Error(d.error||'Request failed');return d;
}
function lock(message){ready=false;queued=null;status.textContent=message;rows.forEach(r=>r.slider.disabled=true);}
async function poll(){
 if(fault||busy)return;
 try{
  const d=await api('/status');
  if(fault)return;
  if(!Object.keys(d.limits).length){lock('Locked by original Pi calibration or STOP checks.');return;}
  if(JSON.stringify(currentLimits)!==JSON.stringify(d.limits)){
   queued=null;currentLimits=d.limits;
   rows.forEach((r,i)=>{const [lo,hi]=d.limits[keys[i]];r.slider.min=lo;r.slider.max=hi;r.slider.value=(lo+hi)/2;r.out.textContent='Not commanded';});
  }
  ready=true;rows.forEach(r=>r.slider.disabled=false);status.textContent='Connected · original calibrated limits enforced';
 }catch(e){fault=true;lock('Connection lost. Check arm and controller before reopening. '+e.message);}
}
setInterval(async()=>{
 if(!ready||fault||busy||!queued)return;
 const target=queued;queued=null;busy=true;
 try{const d=await api('/move',target);if(d.hardware_moved!==true)throw Error('No hardware acknowledgement');}
 catch(e){fault=true;lock('Movement uncertain or rejected. Check hardware: '+e.message);}
 finally{busy=false;}
},200);
document.getElementById('stop').onclick=async()=>{
 fault=true;lock('STOP requested…');
 try{const d=await api('/stop',{});status.textContent=d.stop_latched?'STOP latched · last PWM held':'STOP not confirmed — use physical power cutoff if needed';}
 catch(e){status.textContent='STOP not confirmed — use physical power cutoff if needed. '+e.message;}
};
window.addEventListener('blur',()=>{queued=null;});
document.addEventListener('visibilitychange',()=>{if(document.hidden)queued=null;});
poll();setInterval(poll,1200);
</script></html>""".replace("__TOKEN__", TOKEN)

class Handler(http.server.BaseHTTPRequestHandler):
    def reply(self, code, value, html=False):
        body=(value if html else json.dumps(value)).encode()
        self.send_response(code)
        self.send_header("Content-Type","text/html; charset=utf-8" if html else "application/json")
        self.send_header("Cache-Control","no-store")
        self.send_header("Content-Length",str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def do_GET(self):
        if self.path == "/":
            return self.reply(200,HTML,True)
        if self.path != "/status" or self.headers.get("X-IRIS-Token") != TOKEN:
            return self.reply(403,{"error":"Rejected"})
        try:
            return self.reply(200,{"limits":limits(request_pi({"command":"PING"}))})
        except Exception as e:
            return self.reply(502,{"error":str(e)})
    def do_POST(self):
        global LAST
        if self.headers.get("X-IRIS-Token") != TOKEN:
            return self.reply(403,{"error":"Rejected"})
        try:
            n=int(self.headers.get("Content-Length","0"))
            if not 1 <= n <= 512: raise ValueError("Invalid body")
            data=json.loads(self.rfile.read(n))
            if self.path == "/stop":
                STOP.set()
                with LOCK:
                    result=request_pi({"command":"STOP"})
                return self.reply(200,result)
            if self.path != "/move": return self.reply(404,{"error":"Unknown path"})
            ch,angle=data.get("channel"),data.get("angle")
            if type(ch) is not int or not 0 <= ch <= 6 or type(angle) not in (int,float) or not math.isfinite(angle):
                raise ValueError("Invalid target")
            with LOCK:
                allowed=limits(request_pi({"command":"PING"}))
                if not allowed: raise PermissionError("Original controller safety gate is closed")
                lo,hi=allowed[NAMES[ch]]
                if not lo <= angle <= hi: raise ValueError("Outside calibrated limits")
                if time.monotonic()-LAST < 0.18: raise ValueError("Command rate exceeded")
                if STOP.is_set(): raise PermissionError("STOP requested")
                LAST=time.monotonic()
                cmd=({"command":"SET_ANGLES","angles":{"4":angle,"5":angle}} if ch in (4,5)
                     else {"command":"SET_ANGLE","channel":ch,"angle":angle})
                result=request_pi(cmd)
                if result.get("hardware_moved") is not True:
                    STOP.set()
                    raise RuntimeError(result.get("error","Movement not acknowledged"))
            return self.reply(200,result)
        except Exception as e:
            STOP.set()
            return self.reply(400,{"error":str(e)})

def main():
    host=os.environ.get("IRIS_PI_SSH","genos@genos.local")
    ssh=subprocess.Popen(["ssh","-N","-o","ExitOnForwardFailure=yes","-L",
                          f"127.0.0.1:{PORT}:127.0.0.1:8766",host])
    try:
        for _ in range(100):
            if ssh.poll() is not None: raise RuntimeError("SSH exited")
            try:
                if request_pi({"command":"PING"}).get("status")=="ok": break
            except (OSError,RuntimeError): pass
            time.sleep(.3)
        else: raise RuntimeError("Existing Pi controller is not reachable")
        with http.server.ThreadingHTTPServer(("127.0.0.1",18765),Handler) as server:
            webbrowser.open("http://127.0.0.1:18765")
            print("IRIS sliders: http://127.0.0.1:18765")
            server.serve_forever()
    except KeyboardInterrupt: pass
    finally:
        STOP.set()
        ssh.terminate()
        ssh.wait()

if __name__=="__main__":
    main()

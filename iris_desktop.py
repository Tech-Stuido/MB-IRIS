#!/usr/bin/env python3
"""Cross-platform IRIS desktop launcher. Uses the system browser for camera permissions."""
import os
import sys
import json
import socket
import subprocess
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox

ROOT=Path(__file__).resolve().parent
CONFIG=Path.home()/".config"/"mb-iris"
URL="http://127.0.0.1:8765"
REMOTE="""set -eu
cd "$HOME/MB-IRIS"
if ss -H -ltn 'sport = :8766' | grep -q .; then
 echo 'Existing controller retained.'
else
 mkdir -p "$HOME/.local/state/mb-iris"
 nohup env IRIS_ENABLE_HARDWARE=1 IRIS_CALIBRATION_MODE=0 IRIS_CALIBRATION_CHANNEL=0 IRIS_GRIPPER_ONLY=1 IRIS_ALLOW_COORDINATED_MOTION=0 .venv/bin/python pi/iris_pca9685_server.py >"$HOME/.local/state/mb-iris/controller.log" 2>&1 </dev/null &
 sleep 2
fi
"""

class App:
    def __init__(self,root):
        self.root=root
        self.root.title("IRIS Robot Control Center")
        self.root.geometry("620x490")
        self.bridge=None
        self.ssh=None
        self.starting=False
        self.closing=False
        CONFIG.mkdir(parents=True,exist_ok=True)
        self.settings=CONFIG/"desktop.json"
        try: settings=json.loads(self.settings.read_text())
        except (OSError,ValueError): settings={}
        self.host=tk.StringVar(value=settings.get("host","192.168.1.196"))
        self.user=tk.StringVar(value=settings.get("user","genos"))
        try: saved=(CONFIG/"gemini.key").read_text().strip()
        except OSError: saved=""
        self.key=tk.StringVar(value=saved)
        self.connect=tk.BooleanVar(value=True)
        box=ttk.Frame(root,padding=24);box.pack(fill="both",expand=True)
        ttk.Label(box,text="IRIS",font=("TkDefaultFont",24,"bold")).pack(anchor="w")
        ttk.Label(box,text="Vision and physical robot control").pack(anchor="w",pady=(0,16))
        for label,var,secret in [("Raspberry Pi IP address",self.host,False),("Pi username",self.user,False),("Gemini API key",self.key,True)]:
            ttk.Label(box,text=label).pack(anchor="w")
            ttk.Entry(box,textvariable=var,show="*" if secret else "").pack(fill="x",pady=(2,10))
        ttk.Checkbutton(box,text="Connect to Pi using SSH key authentication",variable=self.connect).pack(anchor="w")
        ttk.Label(box,text="Keep servo power off during startup. Existing STOP locks remain active.",wraplength=550).pack(anchor="w",pady=10)
        self.status=tk.StringVar(value="Ready. Camera opens in your default browser.")
        ttk.Label(box,textvariable=self.status,wraplength=550).pack(anchor="w",pady=8)
        row=ttk.Frame(box);row.pack(fill="x")
        self.start=ttk.Button(row,text="Start IRIS",command=self.launch);self.start.pack(side="left")
        ttk.Button(row,text="Open dashboard",command=lambda:webbrowser.open(URL)).pack(side="left",padx=8)
        ttk.Button(row,text="Exit",command=self.close).pack(side="right")
        root.protocol("WM_DELETE_WINDOW",self.close)

    def report(self,msg):
        if not self.closing:self.root.after(0,lambda:self.status.set(msg))

    def launch(self):
        if self.starting or self.bridge is not None and self.bridge.poll() is None:return
        key=self.key.get().strip()
        host=self.host.get().strip();user=self.user.get().strip()
        if not key or not host or not user or not all(c.isalnum() or c in ".-:" for c in host) or not all(c.isalnum() or c in "_-" for c in user):
            messagebox.showerror("IRIS","Enter a valid Pi address, username and API key.");return
        if self.connect.get() and not messagebox.askokcancel("Robot startup","Confirm external servo power is off before starting the Pi controller."):
            return
        self.settings.write_text(json.dumps({"host":host,"user":user}))
        # Reuse existing launcher credential format; on Windows inherited profile ACLs apply.
        path=CONFIG/"gemini.key"
        if path.is_symlink():messagebox.showerror("IRIS","Credential file cannot be a symbolic link.");return
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
        with os.fdopen(fd,"w") as f:f.write(key+"\n")
        if os.name!="nt":os.chmod(path,0o600)
        self.starting=True;self.start.config(state="disabled")
        threading.Thread(target=self.worker,args=(host,user,key,self.connect.get()),daemon=True).start()

    def worker(self,host,user,key,connect):
        try:
            env=dict(os.environ,GEMINI_API_KEY=key,IRIS_GEMINI_MODEL="gemini-robotics-er-2-preview",IRIS_TRANSPORT="ssh",IRIS_ALLOW_AUTONOMOUS_MOTION="0",IRIS_ALLOW_PRESET_MOTIONS="0")
            if connect:
                try:
                    self.report("Connecting to Raspberry Pi…")
                    opts=["ssh","-o","BatchMode=yes","-o","ConnectTimeout=8","-o","StrictHostKeyChecking=yes"]
                    target=user+"@"+host
                    subprocess.run(opts+[target,"bash -s"],input=REMOTE,text=True,check=True,timeout=25,capture_output=True)
                    with socket.socket() as probe:
                        probe.settimeout(1)
                        occupied=probe.connect_ex(("127.0.0.1",8766))==0
                    if not occupied:
                        self.ssh=subprocess.Popen(opts+["-N","-o","ExitOnForwardFailure=yes","-o","ServerAliveInterval=15","-L","127.0.0.1:8766:127.0.0.1:8766",target],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                except (OSError,subprocess.SubprocessError):
                    self.report("SSH unavailable. Starting vision-only dashboard; check SSH keys and known hosts.")
            if self.closing:return
            with socket.socket() as probe:
                if probe.connect_ex(("127.0.0.1",8765))==0:raise RuntimeError("Port 8765 already in use. Close the previous IRIS server.")
            log=CONFIG/"desktop.log"
            with log.open("w") as out:
                self.bridge=subprocess.Popen([sys.executable,str(ROOT/"files"/"iris_bridge.py")],cwd=ROOT,env=env,stdout=out,stderr=subprocess.STDOUT)
            for _ in range(60):
                if self.closing:return
                if self.bridge.poll() is not None:raise RuntimeError("Bridge stopped. See "+str(log))
                try:
                    with urllib.request.urlopen(URL+"/commission/status",timeout=1) as r:json.load(r)
                    self.report("IRIS running. Use the dashboard to enable camera and request movement.")
                    webbrowser.open(URL);return
                except OSError:time.sleep(.5)
            raise RuntimeError("Bridge startup timed out. See "+str(log))
        except Exception as e:self.report(str(e))
        finally:
            self.starting=False
            if not self.closing:self.root.after(0,lambda:self.start.config(state="normal"))

    def close(self):
        self.closing=True
        for p in (self.bridge,self.ssh):
            if p is not None and p.poll() is None:p.terminate()
        self.root.destroy()

if __name__=="__main__":
    root=tk.Tk();App(root);root.mainloop()

#!/usr/bin/env python3
"""IRIS wireless controller: Dell SDL gamepad -> original Pi slider application."""
import argparse
import base64
import json
import math
import os
from pathlib import Path
import queue
import shlex
import subprocess
import sys
import threading
import time

HOME=[45,90,90,0,90,180,90]
JOG_STEP=70.0*0.040  # nominal degrees per 40 ms tick

def deadzone(v):
    v=max(-1.,min(1.,float(v)))
    return math.copysign(max(0.,abs(v)-.18)/.82,v)

def add_pad(g):
    import tkinter as tk
    from tkinter import messagebox
    root=g["root"]
    sliders=g["sliders"]
    root.geometry("750x740")
    status=tk.StringVar(value="Controller waiting. Initialize original sliders first.")
    tk.Label(root,textvariable=status,wraplength=700).pack(pady=5)
    tk.Label(root,text="Left stick UP/DOWN: select slider   Right stick LEFT/RIGHT: move selected joint\nX/B: open/close (hold)   Y: home (hold)   A: STOP").pack()
    inbox=queue.Queue()
    def read():
        try:
            for line in sys.stdin:
                inbox.put((time.monotonic(),json.loads(line)))
        finally:
            inbox.put((time.monotonic(),{"lost":True}))
    threading.Thread(target=read,daemon=True).start()
    last=0.
    ready=False
    enabled=False
    packet={}
    choices=[0,1,2,3,4,6]
    selected=0
    selection_held=False
    motion_centered=False
    original_highlights=[(s.cget("highlightthickness"),s.cget("highlightbackground"),s.cget("highlightcolor")) for s in sliders]
    selection_label=tk.StringVar(value="Selected: CH0 — Wrist rotation")
    tk.Label(root,textvariable=selection_label,fg="#1565c0",font=("TkDefaultFont",12,"bold")).pack()
    def highlight():
        ch=choices[selected]
        names={0:"Wrist rotation",1:"Gripper",2:"Wrist pitch",3:"Elbow",4:"Shoulder pair CH4/CH5",6:"Base"}
        selection_label.set(f"Selected: CH{ch} — {names[ch]}")
        for i,s in enumerate(sliders):
            active=i==ch or (ch==4 and i==5)
            thickness,bg,color=original_highlights[i]
            s.configure(highlightthickness=3 if active else thickness,highlightbackground="#2196f3" if active else bg,highlightcolor="#2196f3" if active else color)
    highlight()
    def sync():
        g["target"][:]=g["current"]
        for ch,s in enumerate(sliders):
            cmd=s.cget("command")
            s.configure(command="")
            s.set(g["current"][ch])
            s.configure(command=cmd)
    def disable(reason):
        nonlocal enabled,ready
        if enabled:
            sync()
            if not g["stopped"]:
                for s in sliders:
                    s.configure(state="normal")
        enabled=False
        ready=False
        status.set(reason)
    def toggle():
        nonlocal enabled,ready,selection_held,motion_centered
        if enabled:
            disable("Manual sliders active.")
            return
        if g["pca"] is None or g["stopped"]:
            status.set("Initialize the original sliders first.")
            return
        if time.monotonic()-last>.35 or packet.get("lost"):
            status.set("Connect the wireless controller to Dell first.")
            return
        if any(abs(a-b)>.01 for a,b in zip(g["current"],g["target"])):
            status.set("Wait until the arm stops moving.")
            return
        if not messagebox.askokcancel("Gamepad","Arm supported, workspace clear, original slider angles match actual arm, physical power cutoff ready?"):
            return
        sync()
        enabled=True
        ready=False
        selection_held=False
        motion_centered=False
        for s in sliders:
            s.configure(state="disabled")
        status.set("Release all buttons and center both sticks.")
    tk.Button(root,text="Enable / disable gamepad",command=toggle).pack(pady=5)
    def tick():
        nonlocal last,packet,ready,enabled,selected,selection_held,motion_centered
        try:
            while True:
                try:
                    stamp,msg=inbox.get_nowait()
                except queue.Empty:
                    break
                if msg.get("lost"):
                    disable("Controller disconnected — motion held.")
                    packet={}
                    last=0.
                elif msg.get("stop") and g["pca"] is not None:
                    sync()
                    g["stop"]()
                    enabled=False
                    ready=False
                    status.set("STOP latched — restart to move again.")
                elif "axes" in msg:
                    packet=msg
                    last=stamp
            if g["stopped"]:
                enabled=False
                return
            if enabled and time.monotonic()-last>.35:
                disable("Controller signal lost — motion held.")
            if enabled:
                axes=packet.get("axes",[])
                buttons=packet.get("buttons",{})
                if len(axes)!=4 or not all(type(x) in (float,int) and math.isfinite(x) and abs(x)<=1.001 for x in axes):
                    raise ValueError("Invalid controller packet")
                lx,ly,rx,ry=map(deadzone,axes)
                if not ready:
                    ready=not any((lx,ly,rx,ry)) and not any(buttons.values())
                    if ready:
                        status.set("Gamepad live.")
                if ready:
                    q=g["current"].copy()
                    # Work from last commanded angles, not an accumulating queue.
                    # Existing slider update routine continues to drive PCA9685.
                    if abs(ly)<.15:
                        selection_held=False
                    elif abs(ly)>.55 and not selection_held:
                        selected=(selected+(1 if ly>0 else -1))%len(choices)
                        selection_held=True
                        motion_centered=False
                        highlight()
                    # Require neutral right stick after changing selection.
                    if not rx and not ry:
                        motion_centered=True
                    ch=choices[selected]
                    d=rx if abs(rx)>=abs(ry) else -ry
                    directions={ch:d if motion_centered and not selection_held else 0.}
                    if buttons.get("x") or buttons.get("b"):
                        directions[1]=float(buttons.get("x",False))-float(buttons.get("b",False))
                    if buttons.get("y"):
                        directions={i:0. for i in choices}
                    for ch,d in directions.items():
                        lo,hi=sorted((float(sliders[ch].cget("from")),float(sliders[ch].cget("to"))))
                        cap=JOG_STEP
                        if buttons.get("y"):
                            cap=.5 if ch in (1,6) else 1.  # preserve slower home travel
                        if buttons.get("y"):
                            d=max(-1.,min(1.,(HOME[ch]-q[ch])/cap))
                        q[ch]=max(lo,min(hi,q[ch]+d*cap))
                    q[5]=270-q[4]
                    g["target"][:]=q
                    for ch,s in enumerate(sliders):
                        cmd=s.cget("command")
                        s.configure(command="",state="normal")
                        s.set(q[ch])
                        s.configure(command=cmd,state="disabled")
        except Exception as exc:
            disable("Gamepad paused: "+str(exc))
        root.after(40,tick)
    root.after(40,tick)

def pi():
    import fcntl
    lock=Path.home()/".cache"/"iris-learning-pca.lock"
    lock.parent.mkdir(parents=True,exist_ok=True)
    lease=lock.open("w")
    fcntl.flock(lease,fcntl.LOCK_EX|fcntl.LOCK_NB)
    path=Path.home()/"MB-IRIS"/"files"/"iris_angle_sliders.py"
    old={"iris_angle_sliders.py","iris_pca9685_server.py","iris_local_claw.py","iris_manual_arm.py"}
    for f in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            if int(f.parent.name)==os.getpid():continue
            a=f.read_bytes().decode(errors="replace").split("\0")
            if any(Path(x).name in old for x in a[:5]):
                raise RuntimeError("Close the old slider and servo controller first.")
        except (FileNotFoundError,PermissionError,ProcessLookupError):
            pass
    source=path.read_text()
    if source.count("root.mainloop()")!=1:
        raise RuntimeError("Unexpected original slider version; not modified.")
    # Adapt only the known working global slider version in memory.
    # Never modify the Pi's original file or its PWM mapping.
    import ast
    import re
    tree=ast.parse(source)
    if not any(isinstance(n,ast.FunctionDef) and n.name=="update" for n in tree.body):
        raise RuntimeError("Different slider version: cannot safely apply the speed adapter.")
    source,n=re.subn(r"(?m)^([ \t]*)speed\s*=\s*0?\.5\s+if\s+ch\s*==\s*6\s+else\s+[12](?:\.0)?[ \t]*$",r"\g<1>speed = 2.8",source,count=1)
    if not n:
        source,n=re.subn(r"max\(\s*-0?\.5\s*,\s*min\(\s*0?\.5\s*,\s*difference\s*\)\s*\)","max(-2.8, min(2.8, difference))",source,count=1)
    if not n:
        raise RuntimeError("Unrecognized original speed limiter; original file unchanged.")
    # Swap only the channel-name list, never the physical ranges or pulses.
    tree=ast.parse(source)
    for node in tree.body:
        if not isinstance(node,ast.Assign) or not any(isinstance(t,ast.Name) and t.id=="names" for t in node.targets):
            continue
        if isinstance(node.value,(ast.List,ast.Tuple)) and len(node.value.elts)==7:
            a,b=node.value.elts[:2]
            if all(isinstance(v,ast.Constant) and isinstance(v.value,str) for v in (a,b)):
                if "gripper" in a.value.lower() and "wrist" in b.value.lower():
                    lines=source.splitlines(keepends=True)
                    # AST byte offsets are safe here because we replace whole assignment.
                    vals=[ast.literal_eval(v) for v in node.value.elts]
                    vals[:2]=[vals[1],vals[0]]
                    lines[node.lineno-1:node.end_lineno]=["names = "+repr(vals)+"\n"]
                    source="".join(lines)
                break
    print("70 deg/s nominal jog rate applied to all channels.",flush=True)
    source=source.replace("root.mainloop()","_add_pad(globals())\nroot.mainloop()")
    exec(compile(source,str(path),"exec"),{"__name__":"__main__","__file__":str(path),"_add_pad":add_pad})

def dell(args):
    os.environ.setdefault("SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS","1")
    os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT","1")
    import pygame
    from pygame._sdl2 import controller as ctl
    pygame.display.init()
    pygame.joystick.init()
    ctl.init()
    def find():
        for i in range(ctl.get_count()):
            if ctl.is_controller(i):
                return ctl.Controller(i)
        return None
    pad=find()
    if pad is None:
        raise SystemExit("No SDL-compatible gamepad. Pair it to Dell in Bluetooth settings or plug in its wireless USB receiver.")
    print("Controller detected:",pad.name,flush=True)
    if args.check:
        print("Checking controller only. No Pi connection.")
        try:
            while pad.attached():
                pygame.event.pump()
                print("sticks:",[pad.get_axis(i) for i in range(4)],"X/B:",pad.get_button(pygame.CONTROLLER_BUTTON_X),pad.get_button(pygame.CONTROLLER_BUTTON_B),flush=True)
                time.sleep(.5)
        except KeyboardInterrupt:
            pass
        return
    b64=base64.b64encode(Path(__file__).read_bytes()).decode("ascii")
    script="import base64;exec(compile(base64.b64decode("+repr(b64)+"),'iris-pad','exec'))"
    remote="cd ~/MB-IRIS && .venv/bin/python -u -c "+shlex.quote(script)+" --pi"
    child=subprocess.Popen(["ssh","-X","-T","-o","ConnectTimeout=8","-o","ServerAliveInterval=5","-o","ServerAliveCountMax=2",args.host,remote],
        stdin=subprocess.PIPE,text=True,bufsize=1)
    keys={"x":pygame.CONTROLLER_BUTTON_X,"b":pygame.CONTROLLER_BUTTON_B,
          "y":pygame.CONTROLLER_BUTTON_Y,"lb":pygame.CONTROLLER_BUTTON_LEFTSHOULDER,
          "rb":pygame.CONTROLLER_BUTTON_RIGHTSHOULDER}
    axes=[pygame.CONTROLLER_AXIS_LEFTX,pygame.CONTROLLER_AXIS_LEFTY,pygame.CONTROLLER_AXIS_RIGHTX,pygame.CONTROLLER_AXIS_RIGHTY]
    try:
        while child.poll() is None:
            pygame.event.pump()
            pygame.event.clear()
            if not pad.attached():
                child.stdin.write(json.dumps({"lost":True})+"\n")
                child.stdin.flush()
                print("Controller disconnected. Restart after reconnecting.")
                break
            msg={"axes":[max(-1.,min(1.,pad.get_axis(i)/32767.)) for i in axes],
                 "buttons":{k:bool(pad.get_button(v)) for k,v in keys.items()},
                 "stop":bool(pad.get_button(pygame.CONTROLLER_BUTTON_A))}
            child.stdin.write(json.dumps(msg)+"\n")
            child.stdin.flush()
            time.sleep(.04)
    except (KeyboardInterrupt,BrokenPipeError):
        pass
    finally:
        try:
            child.stdin.close()
            child.wait(timeout=3)
        except Exception:
            child.terminate()
            child.wait()
        ctl.quit()
        pygame.quit()

if __name__=="__main__":
    if "--pi" in sys.argv:
        pi()
    else:
        p=argparse.ArgumentParser()
        p.add_argument("--host",default="genos@genos.local")
        p.add_argument("--check",action="store_true")
        a=p.parse_args()
        dell(a)

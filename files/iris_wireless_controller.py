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

HOME=[45,90,90,0,80,80,90]

def deadzone(v):
    v=max(-1.,min(1.,float(v)))
    return math.copysign(max(0.,abs(v)-.18)/.82,v)

def add_pad(g):
    import tkinter as tk
    from tkinter import messagebox
    root=g["root"]
    sliders=g["sliders"]
    # Compact layout for small Raspberry Pi displays.
    width = max(320, min(650, root.winfo_screenwidth()-24))
    height = max(240, min(560, root.winfo_screenheight()-80))
    root.geometry(f"{width}x{height}")
    root.resizable(True, True)
    # Correct display names only; the physical channel numbers stay unchanged.
    for ch,name in ((0,"Gripper"),(1,"Wrist rotation")):
        slider=sliders[ch]
        if slider.cget("label"):
            slider.configure(label=f"CH{ch} — {name}")
    def correct_labels(parent):
        for w in parent.winfo_children():
            if isinstance(w,tk.Label):
                label=str(w.cget("text"))
                if re.match(r"^CH\s*0\b",label,re.I):
                    w.configure(text="CH0 — Gripper")
                elif re.match(r"^CH\s*1\b",label,re.I):
                    w.configure(text="CH1 — Wrist rotation")
            correct_labels(w)
    import re
    correct_labels(root)
    status=tk.StringVar(value="Controller waiting. Initialize original sliders first.")
    tk.Label(root,textvariable=status,wraplength=700).pack(pady=5)
    tk.Label(root,text="LB/RB: previous/next servo   Right stick: move selected joint\nX/B: open/close (hold)   Y: home (hold)   A: STOP").pack()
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
    selection_label=tk.StringVar(value="Selected: CH0 — Gripper")
    tk.Label(root,textvariable=selection_label,fg="#1565c0",font=("TkDefaultFont",12,"bold")).pack()
    def highlight():
        ch=choices[selected]
        names={0:"Gripper",1:"Wrist rotation",2:"Wrist pitch",3:"Elbow",4:"Shoulder pair CH4/CH5",6:"Base"}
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
            state=s.cget("state")
            s.configure(command="",state="normal")
            try: s.set(g["current"][ch])
            finally: s.configure(command=cmd,state=state)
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
            status.set("Connect the wireless controller first.")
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
                    lb=bool(buttons.get("lb"))
                    rb=bool(buttons.get("rb"))
                    if not lb and not rb:
                        selection_held=False
                    elif not selection_held:
                        selection_held=True
                        motion_centered=False
                        if lb != rb:
                            selected=(selected+(1 if rb else -1))%len(choices)
                            highlight()
                    # Require neutral right stick after changing selection.
                    if not rx and not ry:
                        motion_centered=True
                    ch=choices[selected]
                    d=rx if abs(rx)>=abs(ry) else -ry
                    directions={ch:d if motion_centered and not selection_held else 0.}
                    if buttons.get("x") or buttons.get("b"):
                        directions[0]=float(buttons.get("x",False))-float(buttons.get("b",False))
                    if buttons.get("y"):
                        directions={i:0. for i in choices}
                    for ch,d in directions.items():
                        lo,hi=sorted((float(sliders[ch].cget("from")),float(sliders[ch].cget("to"))))
                        cap=3.6  # 90 nominal degrees/second at 40 ms
                        if buttons.get("y"):
                            cap=min(cap,.5 if ch==6 or ch==0 else 1.)
                        if buttons.get("y"):
                            d=max(-1.,min(1.,(HOME[ch]-q[ch])/cap))
                        q[ch]=max(lo,min(hi,q[ch]+d*cap))
                    q[5]=160-q[4]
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

    def compact(parent):
        for w in parent.winfo_children():
            if isinstance(w, (tk.Label, tk.Button, tk.Checkbutton, tk.Scale)):
                w.configure(font=("TkDefaultFont", 9))
            if isinstance(w, tk.Label):
                w.configure(wraplength=max(280, width-35))
            if isinstance(w, tk.Scale) and str(w.cget("orient")) == "horizontal":
                w.configure(length=min(340, max(120, width-205)), width=11, sliderlength=17)
            if w.winfo_manager() == "pack":
                w.pack_configure(pady=0, ipady=0)
            elif w.winfo_manager() == "grid":
                w.grid_configure(pady=0, ipady=0)
            compact(w)
    compact(root)
    root.update_idletasks()
    root.geometry(f"{width}x{min(max(height,root.winfo_reqheight()),max(240,root.winfo_screenheight()-80))}")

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
    # Apply the exact Genos source changes in memory; reject unknown versions.
    changes = [
        ("    (90, 180),\n    (90, 180),", "    (0, 160),\n    (0, 160),"),
        ("current = [45, 99, 90, 90, 90, 180, 90]", "current = [45, 99, 90, 90, 80, 80, 90]"),
        ('"iris_presets.json"', '"iris_presets_shoulder160.json"'),
        ("return 1500 + 5 * round((angle - 90) * 100 / 90)", "return 1000 + 5 * round(angle * 200 / 160)"),
        ("target[other] = 270 - target[ch]", "target[other] = 160 - target[ch]"),
        ("current[5] = 270 - current[4]", "current[5] = 160 - current[4]"),
        ("pose[4] + pose[5] - 270", "pose[4] + pose[5] - 160"),
        ('"Check alignment before restoring power."', '"Both shoulders must be aligned at the selected new reference with power OFF. Verify the supported assembled linkage slowly before using wider travel."'),
    ]
    for before, after in changes:
        if source.count(before) != 1:
            raise RuntimeError("Original slider version differs; no calibration changes applied.")
        source = source.replace(before, after, 1)
    # The two shoulder pulse commands must remain exactly complementary.
    source = source.replace("us = pulse(ch, current[ch])", "us = (3000 - pulse(4, current[4])) if ch == 5 else pulse(ch, current[ch])", 1)
    # Raise the existing slew limit to 90 nominal degrees/second.
    # Preserve original PWM and travel calibration.
    import re
    source,n=re.subn(r"speed\s*=\s*0\.5\s+if\s+ch\s*==\s*6\s+else\s+1(?:\.0)?\b", "speed = 3.6",source,count=1)
    if not n:
        # Exact limiter in the Genos source supplied by the operator.
        old_step = "current[ch] += max(-0.5, min(0.5, difference))"
        if source.count(old_step) == 1:
            source = source.replace(old_step, "step = 3.6\n                current[ch] += max(-step, min(step, difference))", 1)
            n = 1
    if not n: raise RuntimeError("Unknown slew limiter; no motion started.")
    print("Shoulders: 0–160 nominal; all joints 90 deg/s nominal.",flush=True)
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
        raise SystemExit("No SDL-compatible gamepad. Pair it to this computer in Bluetooth settings or plug in its wireless USB receiver.")
    print("Controller detected:",pad.name,flush=True)
    if args.check:
        print("Checking controller only. No servo commands.")
        try:
            while pad.attached():
                pygame.event.pump()
                print("sticks:",[pad.get_axis(i) for i in range(4)],"X/B:",pad.get_button(pygame.CONTROLLER_BUTTON_X),pad.get_button(pygame.CONTROLLER_BUTTON_B),"LB/RB:",pad.get_button(pygame.CONTROLLER_BUTTON_LEFTSHOULDER),pad.get_button(pygame.CONTROLLER_BUTTON_RIGHTSHOULDER),flush=True)
                time.sleep(.5)
        except KeyboardInterrupt:
            pass
        return
    b64=base64.b64encode(Path(__file__).read_bytes()).decode("ascii")
    script="import base64;exec(compile(base64.b64decode("+repr(b64)+"),'iris-pad','exec'))"
    remote="cd ~/MB-IRIS && .venv/bin/python -u -c "+shlex.quote(script)+" --pi"
    command = [sys.executable, str(Path(__file__).resolve()), "--pi"] if args.local else ["ssh","-X","-T","-o","ConnectTimeout=8","-o","ServerAliveInterval=5","-o","ServerAliveCountMax=2",args.host,remote]
    child=subprocess.Popen(command, stdin=subprocess.PIPE,text=True,bufsize=1)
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
        p.add_argument("--local",action="store_true",help="Run input and servo control on the Pi without SSH")
        a=p.parse_args()
        dell(a)

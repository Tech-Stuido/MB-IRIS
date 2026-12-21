#!/usr/bin/env python3
"""IRIS: original slider UI, wireless selected-joint control."""
import argparse
import base64
import json
import math
import os
from pathlib import Path
import shlex
import subprocess
import sys
import threading
import time

SPEED=70.0
TICK_MS=40
HOME=[45,90,90,0,90,180,90]
NAMES=("Wrist rotation","Gripper","Wrist pitch","Elbow","Shoulder A","Shoulder B","Base")
CHOICES=(0,1,2,3,4,6)

def deadzone(v):
    return math.copysign(max(0.,abs(v)-.18)/.82,v)

def jog(current, ranges, selected, axes, buttons, allow_stick, home, dt):
    q=list(current)
    cap=SPEED*min(.04,max(0.,dt))
    rx,ry=axes[2:]
    d=rx if abs(rx)>=abs(ry) else -ry
    dirs={selected:d if allow_stick else 0.}
    if buttons.get("x") or buttons.get("b"):
        dirs={1:float(buttons.get("x",False))-float(buttons.get("b",False))}
    if home:
        dirs={ch:0. for ch in CHOICES}
    for ch,d in dirs.items():
        lo,hi=ranges[ch]
        step=cap
        if home:
            step=min(step, (12.5 if ch in (1,6) else 25.)*dt)
            dest=max(lo,min(hi,HOME[ch]))
            q[ch]+=max(-step,min(step,dest-q[ch]))
        else:
            q[ch]+=d*step
        q[ch]=max(lo,min(hi,q[ch]))
    q[5]=270-q[4]
    return q

def add_pad(g, app=None):
    import tkinter as tk
    from tkinter import ttk, messagebox
    root=app.root if app else g["root"]
    sliders=app.scales if app else g["sliders"]
    ranges=[tuple(sorted((float(s.cget("from")),float(s.cget("to"))))) for s in sliders]
    if len(sliders)!=7 or ranges[4]!=(90.,180.) or ranges[5]!=(90.,180.):
        raise RuntimeError("Unexpected shoulder calibration. Original file unchanged.")
    def current(): return app.current if app else g["current"]
    def goal(): return app.goal if app else g["target"]
    def stopped(): return app.stopped if app else g["stopped"]
    def initialized(): return current() is not None and (app is not None or g["pca"] is not None)
    def set_goal(q):
        if list(goal())==list(q): return
        if app:
            app.goal=list(q)
            app.refresh()
        else:
            g["target"][:]=q
            old_sync=g.get("syncing",False)
            g["syncing"]=True
            try:
                for i,s in enumerate(sliders):
                    if abs(float(s.get())-q[i])<.001: continue
                    cmd=s.cget("command")
                    state=s.cget("state")
                    s.configure(command="",state="normal")
                    try: s.set(q[i])
                    finally: s.configure(command=cmd,state=state)
            finally: g["syncing"]=old_sync
    def hold():
        if initialized(): set_goal(list(current()))
    root.geometry("750x740")
    status=tk.StringVar(value="Connect controller; initialize original sliders if needed.")
    selection=tk.StringVar()
    tk.Label(root,textvariable=selection,fg="#1565c0",font=("TkDefaultFont",12,"bold")).pack()
    tk.Label(root,text="Left stick: select   Right stick: move   X/B: gripper\nY: hold to home   A: STOP",wraplength=700).pack()
    tk.Label(root,textvariable=status,wraplength=700).pack()
    # Single latest packet, plus a latched STOP/disconnect. No queued moves.
    lock=threading.Lock()
    mailbox={"packet":None,"stamp":0.,"stop":False,"lost":False,"seq":0}
    def read():
        try:
            for line in sys.stdin:
                msg=json.loads(line)
                if not isinstance(msg,dict): raise ValueError("Invalid packet")
                with lock:
                    if msg.get("stop"): mailbox["stop"]=True
                    if msg.get("lost"): mailbox["lost"]=True
                    elif "axes" in msg:
                        mailbox["packet"]=msg
                        mailbox["stamp"]=time.monotonic()
                        mailbox["seq"]+=1
        finally:
            with lock: mailbox["lost"]=True
    threading.Thread(target=read,daemon=True).start()
    enabled=False
    neutral=False
    selected=0
    selection_held=False
    motion_centered=False
    seq=-1
    last_tick=time.monotonic()
    # Ttk scales do not support Tk's highlightthickness. Highlight their
    # associated row labels instead; classic scales retain blue borders.
    style=ttk.Style(root)
    style.configure("IRISSelected.TLabel",foreground="#1565c0",font=("TkDefaultFont",11,"bold"))
    row_labels={}
    if app:
        for w in sliders[0].master.winfo_children():
            if isinstance(w,ttk.Label) and str(w.cget("text")).startswith("CH"):
                try:
                    ch=int(str(w.cget("text")).split()[0][2:])
                    if ch in range(7):
                        row_labels[ch]=w
                        w.configure(text=f"CH{ch}  {NAMES[ch]}")
                except (ValueError,IndexError): pass
    else:
        # Correct existing text labels when their channel number is explicit.
        def relabel(parent):
            for w in parent.winfo_children():
                if isinstance(w,(tk.Label,ttk.Label)):
                    t=str(w.cget("text"))
                    for ch in (0,1):
                        if t.startswith(f"CH{ch} ") or t.startswith(f"CH{ch}:"):
                            w.configure(text=f"CH{ch} — {NAMES[ch]}")
                relabel(w)
        relabel(root)
    def highlight():
        ch=CHOICES[selected]
        selection.set(f"Selected: CH{ch} — "+("Shoulder CH4 + CH5" if ch==4 else NAMES[ch]))
        for i,s in enumerate(sliders):
            active=i==ch or (ch==4 and i==5)
            if i in row_labels:
                row_labels[i].configure(style="IRISSelected.TLabel" if active else "TLabel")
            if isinstance(s,tk.Scale):
                s.configure(highlightthickness=3 if active else 1,
                            highlightbackground="#2196f3" if active else root.cget("bg"),
                            highlightcolor="#2196f3")
    highlight()
    def set_manual(on):
        for s in sliders:
            if isinstance(s,ttk.Scale): s.state(["!disabled" if on else "disabled"])
            else: s.configure(state="normal" if on else "disabled")
    # Block saved-position recall while gamepad is enabled, to avoid mixed commands.
    if app:
        original_recall=app.recall
        def block_recall(*args):
            if enabled: status.set("Disable gamepad before recalling a preset.")
            else: original_recall(*args)
        def visit(parent):
            for w in parent.winfo_children():
                if isinstance(w,ttk.Button) and str(w.cget("text"))=="Go to position":
                    w.configure(command=block_recall)
                visit(w)
        visit(root)
    def disable(reason):
        nonlocal enabled,neutral
        if enabled:
            hold()
            if not stopped(): set_manual(True)
        enabled=False
        neutral=False
        status.set(reason)
    def toggle():
        nonlocal enabled,neutral,selection_held,motion_centered,seq
        if enabled:
            disable("Manual sliders active.")
            return
        if not initialized() or stopped():
            status.set("Initialize sliders first, or restart after STOP.")
            return
        with lock: snapshot=dict(mailbox)
        if snapshot["lost"] or snapshot["stop"] or time.monotonic()-snapshot["stamp"]>.35:
            status.set("Controller signal unavailable.")
            return
        if any(abs(a-b)>.01 for a,b in zip(current(),goal())):
            status.set("Wait until the existing move finishes.")
            return
        if not messagebox.askokcancel("Gamepad","Support arm, verify starting angles and clear workspace. Keep physical power cutoff accessible. Enable?"):
            return
        if stopped(): return
        hold()
        enabled=True
        neutral=False
        selection_held=False
        motion_centered=False
        seq=-1
        set_manual(False)
        status.set("Center both sticks and release buttons.")
    tk.Button(root,text="Enable / disable gamepad",command=toggle).pack(pady=5)
    def tick():
        nonlocal enabled,neutral,selected,selection_held,motion_centered,seq,last_tick
        now=time.monotonic()
        dt=min(.04,max(0.,now-last_tick))
        last_tick=now
        try:
            with lock: m=dict(mailbox)
            if stopped():
                enabled=False
                return
            if m["stop"]:
                hold()
                (app.stop if app else g["stop"])()
                enabled=False
                status.set("STOP latched. Restart to resume.")
                return
            if enabled and (m["lost"] or now-m["stamp"]>.35):
                disable("Controller disconnected — last PWM held.")
            if not enabled: return
            if m["seq"]==seq:
                # Do not replay a previous motion packet.
                hold()
                return
            seq=m["seq"]
            p=m["packet"]
            raw=p.get("axes",[])
            buttons=p.get("buttons",{})
            if (len(raw)!=4 or not all(type(v) in (int,float) and math.isfinite(v) and abs(v)<=1.001 for v in raw)
                    or not isinstance(buttons,dict) or not all(type(v) is bool for v in buttons.values())):
                raise ValueError("Invalid gamepad input")
            axes=tuple(deadzone(max(-1.,min(1.,v))) for v in raw)
            lx,ly,rx,ry=axes
            if not neutral:
                neutral=not any(axes) and not any(buttons.values())
                if neutral: status.set("Gamepad live — 70°/s max.")
                return
            if abs(ly)<.15: selection_held=False
            elif abs(ly)>.55 and not selection_held:
                selected=(selected+(1 if ly>0 else -1))%len(CHOICES)
                selection_held=True
                motion_centered=False
                highlight()
            if not rx and not ry: motion_centered=True
            # A neutral controller remains enabled indefinitely; no idle timer.
            q=jog(current(),ranges,CHOICES[selected],axes,buttons,
                  motion_centered and not selection_held,buttons.get("y",False),dt)
            set_goal(q)
        except Exception as exc:
            try: disable("Gamepad paused: "+str(exc))
            except Exception:
                (app.stop if app else g["stop"])()
        finally:
            root.after(TICK_MS,tick)
    root.after(TICK_MS,tick)

def pi():
    import ast
    import fcntl
    import re
    import runpy
    lock=Path.home()/".cache"/"iris-learning-pca.lock"
    lock.parent.mkdir(parents=True,exist_ok=True)
    lease=lock.open("a")
    fcntl.flock(lease,fcntl.LOCK_EX|fcntl.LOCK_NB)
    path=Path.home()/"MB-IRIS"/"files"/"iris_angle_sliders.py"
    old={"iris_angle_sliders.py","iris_pca9685_server.py","iris_local_claw.py","iris_manual_arm.py"}
    for f in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            if int(f.parent.name)==os.getpid(): continue
            a=f.read_bytes().decode(errors="replace").split("\0")
            if any(Path(x).name in old for x in a[:5]):
                raise RuntimeError("Close original sliders and other servo programs first.")
        except (FileNotFoundError,PermissionError,ProcessLookupError): pass
    source=path.read_text()
    tree=ast.parse(source)
    if {"App","PWM"} <= {n.name for n in tree.body if isinstance(n,ast.ClassDef)}:
        # The recovered class-based slider: use its original PWM, UI and tick.
        import tkinter as tk
        import importlib.util
        spec=importlib.util.spec_from_file_location("iris_original_sliders",path)
        mod=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        if not all(hasattr(mod,x) for x in ("App","PWM","SPEED","NAMES","RANGES","TICK_MS")):
            raise RuntimeError("Unsupported slider interface.")
        mod.SPEED=SPEED
        mod.NAMES=NAMES
        root=tk.Tk()
        root.withdraw()
        pwm=mod.PWM()
        try:
            app=mod.App(root,pwm)
            add_pad(vars(mod),app)
            root.deiconify()
            root.mainloop()
        finally:
            try: pwm.close()
            except Exception: pass
        return
    # Older global Tk slider: only recognize the known exact update limiter.
    if source.count("root.mainloop()")!=1 or not any(isinstance(n,ast.FunctionDef) and n.name=="update" for n in tree.body):
        raise RuntimeError("Unsupported original slider version; no motion started.")
    source,n=re.subn(r"(?m)^([ \t]*)speed\s*=\s*0?\.5\s+if\s+ch\s*==\s*6\s+else\s+[12](?:\.0)?[ \t]*$",r"\g<1>speed = 2.8",source,count=1)
    if not n:
        source,n=re.subn(r"max\(\s*-0?\.5\s*,\s*min\(\s*0?\.5\s*,\s*difference\s*\)\s*\)","max(-2.8, min(2.8, difference))",source,count=1)
    if not n: raise RuntimeError("Unknown speed limiter; original file unchanged.")
    source=source.replace("root.mainloop()","_add_pad(globals())\nroot.mainloop()")
    exec(compile(source,str(path),"exec"),{"__name__":"__main__","__file__":str(path),"_add_pad":add_pad})

def self_test():
    ranges=((0,90),(0,180),(0,180),(0,180),(90,180),(90,180),(0,180))
    q=[45,90,90,90,100,170,90]
    assert jog(q,ranges,0,(0,0,0,0),{},True,False,.04)==q
    for ch in CHOICES:
        n=jog(q,ranges,ch,(0,0,1,0),{},True,False,.04)
        assert abs(n[ch]-q[ch]-2.8)<1e-8
        assert n[4]+n[5]==270
        assert all(n[i]==q[i] for i in range(7) if i!=ch and not(ch==4 and i==5))
    assert jog(q,ranges,0,(0,0,1,0),{"x":True},True,False,.04)[0]==q[0]
    assert jog(q,ranges,0,(0,0,1,0),{"x":True},True,False,.04)[1]>q[1]
    assert jog(q,ranges,0,(0,0,1,0),{},False,False,.04)==q
    q[0]=89
    assert jog(q,ranges,0,(0,0,1,0),{},True,False,.04)[0]==90
    print("Jog logic self-test passed (no hardware).")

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
    if "--self-test" in sys.argv:
        self_test()
    elif "--pi" in sys.argv:
        pi()
    else:
        p=argparse.ArgumentParser()
        p.add_argument("--host",default="genos@genos.local")
        p.add_argument("--check",action="store_true")
        a=p.parse_args()
        dell(a)

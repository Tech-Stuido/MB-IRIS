#!/usr/bin/env python3
"""Add camera-based AI aiming to the existing Pi Tk slider, without changing it."""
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

def correction(j1,j2,error):
    a,c=j1
    b,d=j2
    det=a*d-b*c
    if min(math.hypot(*j1),math.hypot(*j2))<1.0 or abs(det)<.25*math.hypot(*j1)*math.hypot(*j2):
        raise ValueError("Camera cannot distinguish the two joint movements.")
    x,y=error
    u=(d*x-b*y)/det
    v=(-c*x+a*y)/det
    scale=min(.25,1/max(1,abs(u),abs(v)))
    return u*scale,v*scale

def add_vision(g):
    import tkinter as tk
    from tkinter import messagebox
    root=g["root"]
    sliders=g["sliders"]
    root.geometry("800x920")
    panel=tk.Frame(root)
    panel.pack(pady=3)
    camera=tk.Label(panel,text="Waiting for camera...")
    camera.pack(side="left",padx=8)
    controls=tk.Frame(panel)
    controls.pack(side="left",fill="y")
    label=tk.StringVar(value="cup")
    status=tk.StringVar(value="Put bright pink/magenta tape on the gripper tip.")
    tk.Label(controls,text="AI camera control",font=("Arial",14,"bold")).pack()
    tk.Label(controls,text="Object (cup, bottle, sports ball, apple...)").pack()
    tk.Entry(controls,textvariable=label,width=27).pack()
    incoming=queue.Queue()
    def reader():
        try:
            for line in sys.stdin:
                incoming.put(json.loads(line))
        finally:
            incoming.put({"closed":True})
    threading.Thread(target=reader,daemon=True).start()
    mode="idle"
    origin=None
    bounds={}
    marker0=None
    j1=j2=None
    delta=0
    pending=None
    serial=0
    sent=0.
    settled=0.
    last=0.
    steps=0
    previous_error=None
    worse=0
    previous_target=None
    photo=None
    active_label=""
    axes=(6,3)
    def sync_sliders():
        for ch,s in enumerate(sliders):
            cmd=s.cget("command")
            s.configure(command="",state="normal")
            s.set(g["current"][ch])
            s.configure(command=cmd)
    def stop_ai(reason="AI stopped. Manual control available."):
        nonlocal mode,pending,settled
        was=mode!="idle"
        mode="idle"
        pending=None
        settled=0.
        if was:
            g["target"][:]=g["current"]
            if not g["stopped"]:
                sync_sliders()
        status.set(reason)
    def move(q):
        nonlocal settled
        if g["stopped"] or g["pca"] is None:
            raise ValueError("Servo control unavailable")
        for ch in axes:
            lo,hi=bounds[ch]
            if not lo-1e-6<=q[ch]<=hi+1e-6:
                raise ValueError("Reached the selected small movement window")
        if any(q[ch]!=origin[ch] for ch in range(7) if ch not in axes):
            raise ValueError("Unexpected joint target")
        g["target"][:]=q
        settled=0.
    def start():
        nonlocal mode,origin,bounds,pending,settled,steps,previous_error,worse,previous_target,active_label
        if mode!="idle" or g["stopped"] or g["pca"] is None:
            status.set("Initialize the original sliders first.")
            return
        if any(abs(a-b)>.01 for a,b in zip(g["current"],g["target"])):
            status.set("Wait until the current movement finishes.")
            return
        if not label.get().strip():
            status.set("Enter an object name.")
            return
        if not messagebox.askokcancel("Supervised AI aiming",
                "Clear the workspace. Support the arm. Confirm that base and elbow may each move up to 8 degrees either side of their current angles, with no collision. Keep the physical servo power cutoff ready."):
            return
        origin=g["current"].copy()
        bounds={ch:(max(0,origin[ch]-8),min(180,origin[ch]+8)) for ch in axes}
        for s in sliders:
            s.configure(state="disabled")
        active_label=label.get().strip().lower()
        mode="baseline"
        pending=None
        settled=0.
        steps=0
        previous_error=None
        previous_target=None
        worse=0
        status.set("Finding object and gripper marker...")
    tk.Button(controls,text="AI AIM AT OBJECT",command=start,width=23).pack(pady=4)
    tk.Button(controls,text="STOP AI",command=stop_ai,width=23).pack()
    tk.Label(controls,textvariable=status,wraplength=320,justify="left").pack(pady=4)
    def test_joint(ch):
        nonlocal delta
        q=origin.copy()
        delta=2 if q[ch]+2<=bounds[ch][1] else -2
        q[ch]+=delta
        move(q)
    def dist(a,b):
        return math.hypot(a[0]-b[0],a[1]-b[1])
    def process(m):
        nonlocal photo,mode,marker0,j1,j2,steps,previous_error,worse,previous_target
        if m.get("png"):
            photo=tk.PhotoImage(data=m["png"])
            camera.configure(image=photo,text="")
        if mode=="idle":
            status.set(m.get("status","Camera live"))
            return
        marker=m.get("marker")
        target=m.get("object")
        if not marker or not target or m.get("age",99)>2.5:
            raise ValueError(m.get("status","No fresh object and gripper observation"))
        if previous_target and dist(target,previous_target)>35:
            raise ValueError("Object moved too far; restart aiming.")
        previous_target=target
        if mode=="baseline":
            marker0=marker
            mode="base_test"
            test_joint(axes[0])
            status.set("Measuring base response (2 degrees)")
        elif mode=="base_test":
            j1=tuple((v-u)/delta for u,v in zip(marker0,marker))
            mode="base_return"
            move(origin.copy())
        elif mode=="base_return":
            if dist(marker,marker0)>12:
                raise ValueError("Gripper did not return to its reference.")
            marker0=marker
            mode="elbow_test"
            test_joint(axes[1])
            status.set("Measuring elbow response (2 degrees)")
        elif mode=="elbow_test":
            j2=tuple((v-u)/delta for u,v in zip(marker0,marker))
            mode="elbow_return"
            move(origin.copy())
        elif mode=="elbow_return":
            if dist(marker,marker0)>12:
                raise ValueError("Gripper did not return to its reference.")
            correction(j1,j2,(0,0))
            mode="track"
            status.set("Camera-guided AI movement started.")
        elif mode=="track":
            error=tuple(t-p for t,p in zip(target,marker))
            distance=math.hypot(*error)
            if distance<=12:
                stop_ai("Aligned in camera view. No automatic grasp.")
                return
            if previous_error is not None and distance>previous_error+4:
                worse+=1
            else:
                worse=0
            if worse>=2 or steps>=25:
                raise ValueError("Alignment did not converge; reposition manually.")
            previous_error=distance
            q=g["current"].copy()
            u,v=correction(j1,j2,error)
            for ch,d in zip(axes,(u,v)):
                q[ch]+=d
            move(q)
            steps+=1
            status.set(f"AI aiming: error {distance:.0f} pixels; step {steps}/25")
    def tick():
        nonlocal pending,serial,sent,settled,last,mode
        try:
            if g["stopped"]:
                mode="idle"
                pending=None
                status.set("STOP latched. No AI motion.")
                return
            while True:
                try:
                    msg=incoming.get_nowait()
                except queue.Empty:
                    break
                if msg.get("closed"):
                    stop_ai("Dell disconnected.")
                    g["stop"]()
                    return
                if msg.get("seq")==pending:
                    pending=None
                    process(msg)
            now=time.monotonic()
            if pending is not None and now-sent>5:
                pending=None
                if mode!="idle":
                    stop_ai("Camera response timed out.")
            moving=any(abs(a-b)>.01 for a,b in zip(g["current"],g["target"]))
            if moving:
                settled=0.
            elif not settled:
                settled=now
            if pending is None and now-last>.35 and (mode=="idle" or (settled and now-settled>.4)):
                serial+=1
                pending=serial
                sent=last=now
                name=active_label if mode!="idle" else label.get().strip().lower()
                print(json.dumps({"seq":serial,"label":name}),flush=True)
        except Exception as e:
            stop_ai("AI paused: "+str(e))
        root.after(80,tick)
    root.after(100,tick)

def pi_main():
    import fcntl
    lock=Path.home()/".cache"/"iris-learning-pca.lock"
    lock.parent.mkdir(parents=True,exist_ok=True)
    lease=lock.open("w")
    fcntl.flock(lease,fcntl.LOCK_EX|fcntl.LOCK_NB)
    names={"iris_angle_sliders.py","iris_pca9685_server.py","iris_local_claw.py","iris_manual_arm.py","iris_joint_console.py"}
    for f in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            args=f.read_bytes().decode(errors="replace").split("\0")
            if int(f.parent.name)!=os.getpid() and any(Path(x).name in names for x in args[:5]):
                raise RuntimeError("Close the old slider window and other servo controllers first.")
        except (FileNotFoundError,PermissionError,ProcessLookupError):
            pass
    path=Path.home()/"MB-IRIS"/"files"/"iris_angle_sliders.py"
    text=path.read_text()
    if text.count("root.mainloop()")!=1:
        raise RuntimeError("The original slider file is not the expected version. It was not changed.")
    text=text.replace("root.mainloop()","_add_vision(globals())\nroot.mainloop()")
    exec(compile(text,str(path),"exec"),{"__name__":"__main__","__file__":str(path),"_add_vision":add_vision})

def dell_main(args):
    import cv2
    import numpy as np
    import torch
    from torchvision.models.detection import ssdlite320_mobilenet_v3_large,SSDLite320_MobileNet_V3_Large_Weights
    torch.set_num_threads(4)
    weights=SSDLite320_MobileNet_V3_Large_Weights.DEFAULT
    print("Loading small object detector (about 13 MB on first run)...",flush=True)
    model=ssdlite320_mobilenet_v3_large(weights=weights).eval()
    transform=weights.transforms()
    categories=weights.meta["categories"]
    cap=cv2.VideoCapture(args.camera)
    if not cap.isOpened():
        raise RuntimeError("Camera unavailable. Close other camera applications.")
    lock=threading.Lock()
    done=threading.Event()
    latest=[None,0.]
    def capture():
        while not done.is_set():
            ok,f=cap.read()
            if ok:
                with lock:
                    latest[:]=[cv2.resize(f,(320,240)),time.monotonic()]
            else:
                done.wait(.1)
    thread=threading.Thread(target=capture,daemon=True)
    thread.start()
    b64=base64.b64encode(Path(__file__).read_bytes()).decode("ascii")
    script="import base64;exec(compile(base64.b64decode("+repr(b64)+"),'iris-vision','exec'))"
    remote="cd ~/MB-IRIS && .venv/bin/python -u -c "+shlex.quote(script)+" --pi"
    child=subprocess.Popen(["ssh","-X","-T","-o","ConnectTimeout=8","-o","ServerAliveInterval=5","-o","ServerAliveCountMax=2",args.host,remote],
        stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,bufsize=1)
    try:
        for line in child.stdout:
            try:
                req=json.loads(line)
            except json.JSONDecodeError:
                print(line.rstrip())
                continue
            if "seq" not in req:
                continue
            with lock:
                frame,stamp=latest
                frame=None if frame is None else frame.copy()
            result={"seq":req["seq"],"status":"Camera unavailable","age":99}
            if frame is not None and time.monotonic()-stamp<1.5:
                rgb=cv2.cvtColor(frame,cv2.COLOR_BGR2RGB)
                with torch.inference_mode():
                    pred=model([transform(torch.from_numpy(rgb).permute(2,0,1))])[0]
                matches=[]
                for box,lab,score in zip(pred["boxes"],pred["labels"],pred["scores"]):
                    if float(score)<.45:
                        continue
                    name=categories[int(lab)]
                    if name!=req["label"]:
                        continue
                    x,y,X,Y=map(int,box.tolist())
                    matches.append(((x+X)/2,(y+Y)/2))
                    cv2.rectangle(frame,(x,y),(X,Y),(0,220,0),2)
                    cv2.putText(frame,name,(x,max(13,y-4)),cv2.FONT_HERSHEY_SIMPLEX,.45,(0,220,0),1)
                hsv=cv2.cvtColor(rgb,cv2.COLOR_RGB2HSV)
                mask=cv2.inRange(hsv,np.array([140,130,100]),np.array([169,255,255]))
                contours,_=cv2.findContours(mask,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
                marks=[]
                for contour in contours:
                    if 18<=cv2.contourArea(contour)<=2500:
                        m=cv2.moments(contour)
                        if m["m00"]:
                            marks.append((m["m10"]/m["m00"],m["m01"]/m["m00"]))
                if len(marks)==1:
                    result["marker"]=marks[0]
                    cv2.circle(frame,tuple(map(int,marks[0])),5,(255,0,255),2)
                if len(matches)==1:
                    result["object"]=matches[0]
                result["status"]=f"{req['label']}: {len(matches)} detection(s); pink gripper markers: {len(marks)}"
                ok,enc=cv2.imencode(".png",frame)
                if ok:
                    result["png"]=base64.b64encode(enc.tobytes()).decode()
                result["age"]=time.monotonic()-stamp
            child.stdin.write(json.dumps(result,allow_nan=False)+"\n")
            child.stdin.flush()
    except (KeyboardInterrupt,BrokenPipeError):
        pass
    finally:
        done.set()
        try:
            child.stdin.close()
            child.wait(timeout=3)
        except Exception:
            child.terminate()
            child.wait()
        thread.join(timeout=2)
        cap.release()

def main():
    if "--pi" in sys.argv:
        pi_main()
        return
    p=argparse.ArgumentParser()
    p.add_argument("--host",default="genos@genos.local")
    p.add_argument("--camera",type=int,default=0)
    p.add_argument("--self-test",action="store_true")
    args=p.parse_args()
    if args.self_test:
        assert correction((3,0),(0,3),(12,0))==(1.,0.)
        try:
            correction((3,0),(6,0),(12,0))
        except ValueError:
            pass
        else:
            raise AssertionError("Singular motion accepted")
        print("AI correction math checks passed; no hardware used.")
    else:
        dell_main(args)
if __name__=="__main__":
    main()

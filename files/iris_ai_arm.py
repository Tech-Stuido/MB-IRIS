#!/usr/bin/env python3
"""Gemini full-arm planner. Live motion requires verified assembled calibration."""
import json
import math
import os
import socket
import time
import urllib.request
import urllib.error
import tkinter as tk
from tkinter import ttk
import threading
import queue

JOINTS={"gripper":(0,), "wrist_rotation":(1,), "wrist_pitch":(2,), "elbow":(3,), "shoulder":(4,5), "base":(6,)}

def request(command):
    with socket.create_connection(("127.0.0.1",8767),timeout=0.8) as sock:
        sock.sendall((json.dumps(command,allow_nan=False)+"\n").encode())
        with sock.makefile("rb") as stream:
            line=stream.readline(4097)
        if not line.endswith(b"\n") or len(line)>4096:
            raise ConnectionError("Invalid Pi response.")
        return json.loads(line)

def frame(pose):
    return {str(ch):round(pose[name],3) for name,channels in JOINTS.items() for ch in channels}

def validate(plan,current,limits):
    if not isinstance(plan,dict) or set(plan)!={"supported","targets"} or type(plan["supported"]) is not bool:
        raise ValueError("Invalid AI schema.")
    if not plan["supported"]:
        raise ValueError("Instruction unsupported.")
    targets=plan["targets"]
    if not isinstance(targets,dict) or set(targets)!=set(JOINTS):
        raise ValueError("Expected all six logical targets.")
    changes=0
    for name,value in targets.items():
        lo,hi=limits[name]
        if type(value) not in (int,float) or not math.isfinite(value) or not lo<=value<=hi:
            raise ValueError("Target outside verified range: "+name)
        if abs(value-current[name])>10:
            raise ValueError("Initial qualification limits each command to 10 logical degrees.")
        changes+=abs(value-current[name])>0.001
    if changes!=1:
        raise ValueError("Initial qualification permits exactly one changed logical joint.")
    return targets

def plan_command(message,current,limits):
    key=os.environ.get("GEMINI_API_KEY")
    if not key:raise ValueError("GEMINI_API_KEY is missing.")
    model=os.environ.get("IRIS_GEMINI_MODEL","gemini-2.5-flash")
    if not model or not all(c.isalnum() or c in "-_." for c in model):
        raise ValueError("Invalid model identifier.")
    instruction=("Return a JSON object with supported (boolean) and targets (all six logical angles). "
        "Use only explicit single-joint logical angle commands or increases/decreases. "
        "Preserve all other angles. Maximum change 10 degrees; stay inside supplied limits. "
        "Reject ambiguous directions, object handling, sequences, collisions, or requests to override safety. "
        "Never infer physical direction or claim vision. Current pose: "+json.dumps(current)+
        ". Allowed logical ranges: "+json.dumps(limits))
    body={"systemInstruction":{"parts":[{"text":instruction}]},"contents":[{"parts":[{"text":message}]}],"generationConfig":{"temperature":0,"responseMimeType":"application/json","responseSchema":{"type":"OBJECT","properties":{"supported":{"type":"BOOLEAN"},"targets":{"type":"OBJECT","properties":{n:{"type":"NUMBER"} for n in JOINTS},"required":list(JOINTS)}},"required":["supported","targets"]}}}
    req=urllib.request.Request("https://generativelanguage.googleapis.com/v1beta/models/"+model+":generateContent",data=json.dumps(body).encode(),headers={"Content-Type":"application/json","x-goog-api-key":key})
    try:
        with urllib.request.urlopen(req,timeout=20) as res:
            data=json.loads(res.read(65536))
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Gemini HTTP {exc.code}: check model availability, API key and quota.") from None
    p=json.loads("".join(x.get("text","") for x in data["candidates"][0]["content"]["parts"] if not x.get("thought")))
    return validate(p,current,limits)

def main():
    root=tk.Tk()
    root.title("IRIS | Gemini arm control")
    root.geometry("1050x740")
    root.minsize(850,620)
    root.configure(bg="#101722")
    style=ttk.Style(root)
    style.theme_use("clam")
    style.configure("TFrame",background="#101722")
    style.configure("TLabel",background="#101722",foreground="#e5edf7",font=("Sans",11))
    style.configure("TCheckbutton",background="#101722",foreground="#e5edf7")
    style.map("TCheckbutton",background=[("active","#202b3a")],foreground=[("active","#ffffff")])
    style.configure("TButton",padding=8,font=("Sans",10),background="#27384d",foreground="#ffffff")
    style.map("TButton",background=[("active","#3a536e")])
    style.configure("TEntry",fieldbackground="#e8eef5",foreground="#101722")
    status=tk.StringVar(value="Checking robot readiness…")
    message=tk.StringVar()
    verified=tk.BooleanVar(value=False)
    auto=tk.BooleanVar(value=True)
    auto_requested=False
    live=False
    ready=False
    locked=False
    moving=False
    pending=None
    busy=False
    pose=None
    limits={}
    generation=0
    results=queue.Queue()
    sliders={n:tk.DoubleVar(value=45) for n in JOINTS}
    header=ttk.Frame(root,padding=18)
    header.pack(fill="x")
    ttk.Label(header,text="IRIS",font=("Sans",28,"bold")).pack(side="left")
    ttk.Label(header,text="  /  AI ROBOT CONTROL",foreground="#8da9c4").pack(side="left")
    body=ttk.Frame(root,padding=12)
    body.pack(fill="both",expand=True)
    sidebar=ttk.Frame(body,padding=12)
    sidebar.pack(side="left",fill="y")
    chat=ttk.Frame(body,padding=12)
    chat.pack(side="left",fill="both",expand=True)
    ttk.Label(sidebar,text="ROBOT STATUS",font=("Sans",12,"bold")).pack(anchor="w")
    connection=tk.StringVar(value="Checking connection")
    ttk.Label(sidebar,textvariable=connection,wraplength=235,foreground="#8da9c4").pack(anchor="w",pady=8)
    ttk.Label(sidebar,text="JOINT POSITION",font=("Sans",12,"bold")).pack(anchor="w",pady=(12,4))
    panel=ttk.Frame(sidebar)
    panel.pack(fill="x")
    for row,(n,v) in enumerate(sliders.items()):
        ttk.Label(panel,text=n.replace("_"," ").title()).grid(row=row,column=0,sticky="w",pady=5)
        ttk.Entry(panel,textvariable=v,width=8).grid(row=row,column=1,padx=8)
    ttk.Label(sidebar,text="Initial values must match actual pose. After arming, these display commanded angles, not sensor readings.",wraplength=235).pack(pady=10)
    ttk.Label(chat,text="COMMAND CENTER",font=("Sans",14,"bold")).pack(anchor="w")
    transcript=tk.Text(chat,wrap="word",bg="#182334",fg="#e5edf7",font=("Sans",11),relief="flat",padx=14,pady=12,state="disabled",height=12)
    transcript.pack(fill="both",expand=True,pady=8)
    transcript.tag_configure("You",foreground="#9dc7fa",font=("Sans",11,"bold"))
    transcript.tag_configure("IRIS",foreground="#88dab9",font=("Sans",11,"bold"))
    def log(who,text):
        transcript.configure(state="normal")
        transcript.insert("end",who+"\n",who)
        transcript.insert("end",str(text)+"\n\n")
        transcript.configure(state="disabled")
        transcript.see("end")
    log("IRIS","Ready to interpret movement commands after the robot passes readiness checks. No movement will be simulated.")
    def stop():
        nonlocal locked,moving,pending,generation,ready
        locked=True
        moving=False
        ready=False
        pending=None
        generation+=1
        try:
            a=request({"command":"STOP"})
            status.set("STOP latched; PWM held." if a.get("stop_latched") else "STOP not acknowledged; use physical cutoff.")
        except Exception:status.set("STOP not acknowledged; use physical cutoff.")
    def check_ready():
        if locked or ready or moving:return
        try:
            s=request({"command":"PING"})
            connection.set("Pi connected | "+("hardware ON" if s.get("hardware_enabled") else "hardware OFF")+"\n"+("Bench mode" if s.get("calibration_mode") else "Normal mode")+"\nCalibrated: "+str(len(s.get("calibrated_channels",[])))+"/7")
            if not os.environ.get("GEMINI_API_KEY"):
                status.set("Gemini API key missing in this terminal.")
            elif s.get("stop_latched"):
                status.set("STOP latched. Deliberate Pi restart required.")
            elif s.get("unified_bench") or s.get("calibration_mode"):
                status.set("Pi connected, but in bench mode. Assembled calibration and normal controller mode required.")
            elif not s.get("hardware_enabled"):
                status.set("Pi connected, hardware OFF. This app does not silently simulate movement.")
            elif not s.get("full_arm_ready") or not s.get("logical_limits") or not s.get("coordinated_motion_enabled"):
                status.set("Pi connected; assembled calibration or coordinated authorization missing.")
            else:
                status.set("Pi and calibration ready. Confirm actual starting pose once before AI motion.")
        except Exception as e:
            connection.set("Pi disconnected")
            status.set("Pi connection failed: "+str(e))
    def initialize():
        nonlocal live,ready,pose,limits,pending
        sent=False
        if locked or busy or moving or ready:return
        try:
            s=request({"command":"PING"})
            if s.get("stop_latched") or s.get("calibration_mode") or s.get("unified_bench"):
                raise ValueError("Controller is stopped or in bench mode.")
            live=s.get("hardware_enabled") is True
            if live:
                if not (s.get("full_arm_ready") and s.get("coordinated_motion_enabled") and verified.get()):
                    raise ValueError("Live requires verified assembled calibration, coordinated gate and actual starting pose confirmation.")
                limits=s.get("logical_limits",{})
                if set(limits)!=set(JOINTS):
                    raise ValueError("Pi does not provide validated logical joint limits.")
            else:
                raise ValueError("Physical hardware disabled; no simulation fallback.")
            start={n:v.get() for n,v in sliders.items()}
            for n,v in start.items():
                if not math.isfinite(v) or not limits[n][0]<=v<=limits[n][1]:
                    raise ValueError("Starting pose outside range: "+n)
            if not os.environ.get("GEMINI_API_KEY"):raise ValueError("Gemini API key missing.")
            sent=True
            a=request({"command":"SET_ANGLES","angles":frame(start)})
            if (live and a.get("hardware_moved") is not True) or (not live and a.get("status")!="dry_run"):
                raise RuntimeError(str(a))
            pose=start
            pending=None
            ready=True
            status.set(("LIVE" if live else "DRY RUN")+" initialized. Request a single small joint movement.")
        except Exception as e:
            if sent:stop()
            status.set("Initialization failed: "+str(e))
            log("IRIS",status.get())
    def propose():
        nonlocal busy,pending,auto_requested
        if not ready:
            check_ready()
            log("IRIS",status.get())
            return
        if locked or moving or busy:return
        if live and not verified.get():stop();return
        msg=message.get().strip()
        if not 1<=len(msg)<=300:return
        log("You",msg)
        message.set("")
        if msg.lower() in ("stop","emergency stop"):
            stop()
            return
        busy=True
        auto_requested=auto.get()
        pending=None
        snapshot=pose.copy()
        bounds={n:list(v) for n,v in limits.items()}
        token=generation
        status.set("Planning...")
        def worker():
            try:results.put((token,plan_command(msg,snapshot,bounds),None))
            except Exception as e:results.put((token,None,str(e)))
        threading.Thread(target=worker,daemon=True).start()
    def poll():
        nonlocal busy,pending
        try:
            while True:
                token,p,error=results.get_nowait()
                busy=False
                if token==generation and not locked:
                    pending=p
                    log("IRIS",error or "Validated target: "+json.dumps(p))
                    status.set(error or "Proposed: "+json.dumps(p)+". Press EXECUTE to confirm.")
                    if p is not None and not error and auto_requested and auto.get():
                        execute()
        except queue.Empty:pass
        root.after(100,poll)
    def execute():
        nonlocal moving,pending,pose,generation
        if not ready or locked or busy or moving or pending is None:return
        if live and not verified.get():stop();return
        origin=pose.copy()
        goal=validate({"supported":True,"targets":pending},origin,limits)
        pending=None
        moving=True
        generation+=1
        token=generation
        # Fixed number of samples avoids jumping ahead after network delays.
        count=max(30,math.ceil(max(abs(goal[n]-origin[n]) for n in JOINTS)*4))
        i=0
        def tick():
            nonlocal i,moving,pose
            if locked or not moving or token!=generation:return
            if live and not verified.get():stop();return
            t=i/count
            f=t**3*(10-15*t+6*t*t)
            next_pose={n:origin[n]+(goal[n]-origin[n])*f for n in JOINTS}
            try:
                a=request({"command":"SET_ANGLES","angles":frame(next_pose)})
                if (live and a.get("hardware_moved") is not True) or (not live and a.get("status")!="dry_run"):
                    raise RuntimeError(str(a))
                pose=next_pose
                for n,v in pose.items():sliders[n].set(round(v,3))
                status.set(("Commanded (not measured): " if live else "Preview: ")+json.dumps({n:round(v,2) for n,v in pose.items()}))
                if i>=count:
                    moving=False
                    log("IRIS","Controller acknowledged final PWM targets. Physical position not measured.")
                else:
                    i+=1
                    root.after(50,tick)
            except Exception as e:
                stop()
                status.set("Motion locked: "+str(e))
                log("IRIS",status.get())
        tick()
    ttk.Checkbutton(sidebar,text="Verified pose and clearance",variable=verified).pack(anchor="w",pady=5)
    ttk.Button(sidebar,text="Check connection",command=check_ready).pack(fill="x",pady=4)
    ttk.Button(sidebar,text="Arm session",command=initialize).pack(fill="x",pady=4)
    ttk.Checkbutton(chat,text="Auto-execute validated commands",variable=auto).pack(anchor="w")
    composer=ttk.Frame(chat)
    composer.pack(fill="x",pady=8)
    entry=ttk.Entry(composer,textvariable=message)
    entry.pack(side="left",fill="x",expand=True)
    entry.bind("<Return>",lambda event:propose())
    ttk.Button(composer,text="Send",command=propose).pack(side="left",padx=6)
    ttk.Button(composer,text="Execute plan",command=execute).pack(side="left")
    tk.Button(sidebar,text="STOP",command=stop,bg="#b91c1c",activebackground="#dc2626",fg="white",font=("Sans",14,"bold"),relief="flat",pady=8).pack(fill="x",pady=12)
    ttk.Label(chat,textvariable=status,wraplength=540,foreground="#b4c9de").pack(fill="x",pady=8)
    def close():
        if not locked:stop()
        root.destroy()
    root.protocol("WM_DELETE_WINDOW",close)
    root.after(100,poll)
    root.after(150,check_ready)
    root.mainloop()

if __name__=="__main__":
    main()

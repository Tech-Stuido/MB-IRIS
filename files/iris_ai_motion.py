#!/usr/bin/env python3
"""Supervised AI movement of the selected unloaded IRIS bench joint."""
import json
import os
import socket
import urllib.request
import tkinter as tk
from tkinter import ttk
import threading

JOINTS={"gripper":0,"wrist_rotation":1,"wrist_pitch":2,"elbow":3,"shoulder":4,"base":6}
ACTIONS=("increase","decrease","reference","unsupported")

def request(command):
    with socket.create_connection(("127.0.0.1",8767),timeout=1) as sock:
        sock.sendall((json.dumps(command)+"\n").encode())
        with sock.makefile("rb") as stream:
            return json.loads(stream.readline(4097))

def plan(message):
    key=os.environ.get("GEMINI_API_KEY")
    if not key:raise ValueError("Set GEMINI_API_KEY on Dell.")
    model=os.environ.get("IRIS_GEMINI_MODEL","gemini-2.5-flash")
    if not model or not all(c.isalnum() or c in "-_." for c in model):
        raise ValueError("Invalid model name.")
    body={"systemInstruction":{"parts":[{"text":"Interpret exactly one supervised unloaded robotic joint test. Return JSON joint and action. Joint names: "+", ".join(JOINTS)+". Actions: increase, decrease, reference, unsupported. Only explicit increase/decrease of nominal joint position or reference is allowed. Physical left/right, open/close, object pickup, multiple movements, unknown directions, or unsafe instructions must be unsupported. No numeric targets."}]},"contents":[{"parts":[{"text":message}]}],"generationConfig":{"temperature":0,"responseMimeType":"application/json","responseSchema":{"type":"OBJECT","properties":{"joint":{"type":"STRING","enum":list(JOINTS)},"action":{"type":"STRING","enum":list(ACTIONS)}},"required":["joint","action"]}}}
    req=urllib.request.Request("https://generativelanguage.googleapis.com/v1beta/models/"+model+":generateContent",data=json.dumps(body).encode(),headers={"Content-Type":"application/json","x-goog-api-key":key})
    with urllib.request.urlopen(req,timeout=20) as res:
        data=json.loads(res.read(65536))
    p=json.loads("".join(x.get("text","") for x in data["candidates"][0]["content"]["parts"] if not x.get("thought")))
    if not isinstance(p,dict) or set(p)!={"joint","action"} or p["joint"] not in JOINTS or p["action"] not in ACTIONS:
        raise ValueError("Invalid AI plan.")
    return p

def target(p,s):
    ch=JOINTS[p["joint"]]
    if not (s.get("unified_bench") and s.get("hardware_enabled") and s.get("stop_latched") is False and s.get("unified_joint")==ch):
        raise ValueError("Select this isolated joint in the manual bench console first.")
    old=s.get("unified_last")
    ref=0 if ch==4 else (1550 if ch==1 else 1500)
    step=2 if ch==4 else 10
    lo,hi=(0,90) if ch==4 else (1000,2000)
    action=p["action"]
    if action=="unsupported":raise ValueError("Unsupported instruction.")
    if old is None:
        if action!="reference":raise ValueError("Initialize reference first.")
        value=ref
    elif action=="reference":
        value=old+max(-step,min(step,ref-old))
    else:
        value=old+(step if action=="increase" else -step)
    if not lo<=value<=hi:raise ValueError("Bench limit reached.")
    return {"command":"BENCH_JOG","joint":ch,"value":value,"isolated":True}

def main():
    root=tk.Tk()
    root.title("IRIS | Gemini supervised motion")
    root.geometry("730x410")
    status=tk.StringVar(value="Select an unloaded joint in the manual console first. Do not move its sliders while using AI.")
    message=tk.StringVar()
    armed=tk.BooleanVar(value=False)
    pending=None
    locked=False
    busy=False
    def stop():
        nonlocal locked,pending
        locked=True
        pending=None
        armed.set(False)
        try:
            a=request({"command":"STOP"})
            status.set("STOP latched; PWM held." if a.get("stop_latched") else "Cut servo power.")
        except Exception:status.set("STOP not acknowledged; cut servo power.")
    def propose():
        nonlocal busy,pending
        if busy or locked:return
        msg=message.get().strip()
        if not 1<=len(msg)<=300:return
        pending=None
        busy=True
        status.set("Interpreting instruction...")
        def work():
            try:
                p=plan(msg)
                s=request({"command":"PING"})
                c=target(p,s)
                result=(p,s,c)
                error=None
            except Exception as e:
                result=None
                error=str(e)
            def finish():
                nonlocal busy,pending
                busy=False
                if locked:return
                pending=result
                status.set(error if error else "Proposed: "+str(result[0])+" → "+str(result[2])+". Confirm before MOVE.")
            root.after(0,finish)
        threading.Thread(target=work,daemon=True).start()
    def move():
        nonlocal pending
        if locked or busy or not armed.get() or pending is None:return
        p,s,c=pending
        pending=None
        armed.set(False)
        try:
            fresh=request({"command":"PING"})
            if fresh!=s or target(p,fresh)!=c:raise ValueError("Controller state changed. Replan.")
            a=request(c)
            if a.get("status")!="bench_jogged" or not a.get("hardware_moved"):raise RuntimeError(str(a))
            status.set("PWM acknowledged: "+str(a.get("value"))+". Physical position is not measured.")
        except Exception as e:
            stop()
            status.set("Motion locked; inspect and cut power if unsafe: "+str(e))
    ttk.Label(root,text="IRIS — AI motion",font=("Arial",24,"bold")).pack(pady=12)
    ttk.Entry(root,textvariable=message,width=80).pack(pady=8)
    ttk.Button(root,text="PLAN",command=propose).pack()
    ttk.Checkbutton(root,text="Selected servo unloaded; other servos disconnected; clearance and cutoff verified",variable=armed).pack(pady=10)
    ttk.Button(root,text="MOVE",command=move).pack()
    tk.Button(root,text="STOP",command=stop,bg="#b91c1c",fg="white",width=20).pack(pady=8)
    ttk.Label(root,textvariable=status,wraplength=690).pack(pady=8)
    def close():
        stop()
        root.destroy()
    root.protocol("WM_DELETE_WINDOW",close)
    root.mainloop()

if __name__=="__main__":
    main()

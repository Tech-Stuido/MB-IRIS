"""Unified manual unloaded servo commissioning; no AI or camera."""
import json
import socket
import tkinter as tk
from tkinter import ttk

def request(command):
    with socket.create_connection(("127.0.0.1",8767),timeout=0.8) as sock:
        sock.sendall((json.dumps(command)+"\n").encode())
        with sock.makefile("rb") as stream:
            return json.loads(stream.readline())

root=tk.Tk()
root.title("IRIS | Unified physical bench")
root.geometry("800x680")
joints=[(6,"Base",180),(4,"Shoulder CH4/5",90),(3,"Elbow",180),
        (2,"Wrist pitch",180),(1,"Wrist rotation",180),(0,"Gripper",90)]
choice=tk.IntVar(value=6)
isolated=tk.BooleanVar(value=False)
powered=tk.BooleanVar(value=False)
status=tk.StringVar(value="Cut servo power before selecting an unloaded joint.")
vars={}
sliders={}
active=None
last=None
running=False
locked=False
generation=0
ttk.Label(root,text="IRIS — Physical servo bench",font=("Arial",22,"bold")).pack(pady=10)
panel=ttk.Frame(root,padding=8)
panel.pack(fill="x")
for row,(ch,name,limit) in enumerate(joints):
    v=tk.DoubleVar(value=0 if ch==4 else (99 if ch==1 else limit/2))
    vars[ch]=v
    ttk.Radiobutton(panel,text=name,variable=choice,value=ch).grid(row=row,column=0,sticky="w")
    slider=tk.Scale(panel,from_=0,to=limit,resolution=1,orient="horizontal",length=460,variable=v,state="disabled")
    slider.grid(row=row,column=1,sticky="ew")
    sliders[ch]=slider
panel.columnconfigure(1,weight=1)
def stop():
    global running,locked,generation
    running=False
    locked=True
    generation+=1
    for slider in sliders.values():slider.configure(state="disabled")
    try:
        a=request({"command":"STOP"})
        status.set("STOP latched; PWM held. Restart controller to resume." if a.get("stop_latched") else "STOP not confirmed; cut servo power.")
    except Exception:
        status.set("STOP not confirmed; cut servo power.")
def select():
    global active,last,generation
    if running or locked or not isolated.get():return
    powered.set(False)
    try:
        a=request({"command":"PING"})
        if not a.get("unified_bench") or not a.get("hardware_enabled") or a.get("stop_latched"):
            raise RuntimeError("Unified Pi bench not ready.")
        ch=choice.get()
        a=request({"command":"BENCH_SELECT","joint":ch,"isolated":True,"power_off":True})
        if a.get("status")!="bench_selected":raise RuntimeError(str(a))
        active,last=ch,None
        generation+=1
        for key,slider in sliders.items():slider.configure(state="normal" if key==ch else "disabled")
        status.set("Joint selected. Restore servo power only after confirming reference clearance. Press MOVE to initialize.")
    except Exception as e:
        stop()
        status.set("Selection failed; cut power: "+str(e))
    finally:
        isolated.set(False)
def move():
    global running,last,generation
    if running or locked or active is None or not powered.get():return
    ch=active
    if choice.get()!=ch:
        status.set("Select the requested joint with power off first.")
        return
    pair=ch==4
    reference=0 if pair else (1550 if ch==1 else 1500)
    limit=90 if ch in (0,4) else 180
    goal=vars[ch].get() if pair else 1000+5*round(vars[ch].get()*200/limit)
    origin=reference if last is None else last
    initializing=last is None
    if initializing:goal=reference
    count=max(15,int(abs(goal-origin)/(1.5 if pair else 16))+1)
    index=0
    generation+=1
    token=generation
    running=True
    def tick():
        nonlocal index
        global running,last
        if not running or locked or token!=generation:return
        if not powered.get():stop();return
        t=index/count
        eased=t**3*(10-15*t+6*t*t)
        value=origin+(goal-origin)*eased
        value=round(value,3) if pair else 5*round(value/5)
        try:
            a=request({"command":"BENCH_JOG","joint":ch,"value":value,"isolated":True})
            if a.get("status")!="bench_jogged" or a.get("hardware_moved") is not True:
                raise RuntimeError(str(a))
            last=value
            status.set(f"CH{ch}: commanded {value:g} "+("logical degrees" if pair else "us")+" (not measured)")
            if index>=count or initializing:
                running=False
                if initializing:status.set("Reference initialized. Inspect clearance; then select target and press MOVE.")
            else:
                index+=1
                root.after(50,tick)
        except Exception as e:
            stop()
            status.set("Motion locked; cut power and inspect: "+str(e))
    tick()
ttk.Checkbutton(root,text="Servo power OFF; linkage removed; all nonselected servos disconnected",variable=isolated).pack(pady=4)
ttk.Button(root,text="SELECT JOINT (POWER OFF)",command=select).pack()
ttk.Checkbutton(root,text="Selected unloaded servo(s) powered; clearance verified; cutoff ready",variable=powered).pack(pady=6)
buttons=ttk.Frame(root)
buttons.pack()
ttk.Button(buttons,text="MOVE",command=move).pack(side="left",padx=12)
tk.Button(buttons,text="STOP",bg="#b91c1c",fg="white",command=stop,width=18).pack(side="left")
ttk.Label(root,textvariable=status,wraplength=740).pack(pady=12)
ttk.Label(root,text="Shoulder: CH4 = 90 + s; CH5 = 180 − s. Unloaded commissioning only.\nPower off before switching joints; do not use this mode on assembled linkages.",wraplength=740).pack()
def close():
    if active is not None and not locked:stop()
    root.destroy()
root.protocol("WM_DELETE_WINDOW",close)
root.mainloop()

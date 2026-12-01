"""Manual IRIS console. No AI, camera, bridge or cloud dependency."""
import json
import socket
import time
import tkinter as tk
from tkinter import ttk

def request(command):
    with socket.create_connection(("127.0.0.1", 8767), timeout=0.8) as sock:
        sock.sendall((json.dumps(command)+"\n").encode())
        with sock.makefile("rb") as stream:
            return json.loads(stream.readline())

JOINTS = [("Base rotation", (6,)), ("Shoulder", (4,5)),
          ("Elbow", (3,)), ("Wrist pitch", (2,)),
          ("Wrist rotation", (1,)), ("Gripper", (0,))]
root = tk.Tk()
root.title("IRIS | Manual arm")
root.geometry("720x680")
status = tk.StringVar(value="Connect to the Pi controller. Preview is safe without hardware.")
mode = tk.StringVar(value="Disconnected")
values = []
sliders = []
current = [45.0]*6
running = locked = connected = False
live = False
initialized = False
start_pose = tk.BooleanVar(value=False)
ttk.Label(root,text="IRIS • Manual control",font=("Arial",23,"bold")).pack(pady=12)
ttk.Label(root,textvariable=mode).pack()
panel=ttk.Frame(root,padding=12)
panel.pack(fill="x")
for i,(name,channels) in enumerate(JOINTS):
    v=tk.IntVar(value=45)
    values.append(v)
    ttk.Label(panel,text=name+"  CH"+"/".join(map(str,channels))).grid(row=i,column=0,sticky="w",pady=4)
    slider=tk.Scale(panel,from_=0,to=90,orient="horizontal",length=400,variable=v)
    slider.grid(row=i,column=1,sticky="ew")
    sliders.append(slider)
panel.columnconfigure(1,weight=1)
def frame(pose):
    # Shoulder uses a single logical 0–90 coordinate on both channels.
    # Production calibration must map CH4 increasing and CH5 decreasing.
    return {str(ch):round(pose[i],3) for i,(_,channels) in enumerate(JOINTS) for ch in channels}
def stop():
    global locked,running
    locked=True
    running=False
    try:
        result=request({"command":"STOP"})
        status.set("STOP latched; last PWM held." if result.get("stop_latched") else "STOP not confirmed; use physical cutoff.")
    except Exception:
        status.set("STOP not confirmed; use physical cutoff.")
def connect():
    global connected,live,initialized
    if locked or running:return
    connected=False
    initialized=False
    try:
        a=request({"command":"PING"})
        if a.get("stop_latched"):raise RuntimeError("Controller STOP latched; deliberate restart required.")
        if a.get("calibration_mode"):raise RuntimeError("Restart controller outside individual bench mode.")
        live=bool(a.get("hardware_enabled"))
        if live and not (a.get("full_arm_ready") and a.get("coordinated_motion_enabled")):
            raise RuntimeError("Live locked: all seven assembled calibrations and coordinated motion gate required.")
        connected=True
        mode.set("LIVE • physical motion" if live else "DRY RUN • no physical movement")
        status.set("LIVE: set sliders to actual supported starting pose, confirm, then INITIALIZE." if live else "Connected. Select targets and press MOVE ARM.")
    except Exception as e:
        mode.set("Disconnected / locked")
        status.set(str(e))
def initialize():
    global initialized,current
    if not connected or locked or running or not live or initialized or not start_pose.get():return
    try:
        pose=[v.get() for v in values]
        reply=request({"command":"SET_ANGLES","angles":frame(pose)})
        if reply.get("hardware_moved") is not True:raise RuntimeError(str(reply))
        current=pose
        initialized=True
        status.set("Starting pose commanded; inspect alignment before moving.")
    except Exception as e:
        stop()
        status.set("Initialization failed; locked: "+str(e))
def move():
    global running,current
    if not connected or locked or running:return
    if live and (not initialized or not start_pose.get()):
        status.set("Confirm and initialize actual starting pose first.")
        return
    origin=current[:]
    goal=[v.get() for v in values]
    duration=max(0.6,max(abs(a-b) for a,b in zip(origin,goal))/30)
    started=time.monotonic()
    running=True
    def tick():
        global current,running
        if not running or locked:return
        if live and not start_pose.get():stop();return
        t=min(1.0,(time.monotonic()-started)/duration)
        f=t**3*(10-15*t+6*t*t)
        pose=[a+(b-a)*f for a,b in zip(origin,goal)]
        try:
            reply=request({"command":"SET_ANGLES","angles":frame(pose)})
            if (live and reply.get("hardware_moved") is not True) or (not live and (reply.get("status")!="dry_run" or reply.get("hardware_enabled"))):
                raise RuntimeError(str(reply))
            current=pose
            status.set(("Commanded: " if live else "Preview: ")+ "  ".join(f"{v:.0f}°" for v in pose))
            if t<1:root.after(50,tick)
            else:running=False
        except Exception as e:
            stop()
            status.set("Command failed; locked: "+str(e))
    tick()
ttk.Checkbutton(root,text="Actual starting pose matches sliders; arm supported, clearance and cutoff verified",variable=start_pose).pack(pady=4)
ttk.Button(root,text="INITIALIZE LIVE POSE",command=initialize).pack()
buttons=ttk.Frame(root)
buttons.pack(pady=8)
ttk.Button(buttons,text="CONNECT",command=connect).pack(side="left",padx=5)
ttk.Button(buttons,text="MOVE ARM",command=move).pack(side="left",padx=5)
tk.Button(buttons,text="STOP",bg="#b91c1c",fg="white",command=stop,width=15).pack(side="left",padx=5)
ttk.Label(root,textvariable=status,wraplength=620).pack(padx=12,pady=8)
ttk.Label(root,text="Shoulder: CH4 = 90 + s, CH5 = 180 - s (nominal physical mapping).\nLive requires verified assembled calibration. STOP holds PWM; use physical cutoff if unsafe.",wraplength=620).pack(pady=5)
def close():
    if connected and not locked:stop()
    root.destroy()
root.protocol("WM_DELETE_WINDOW",close)
root.mainloop()

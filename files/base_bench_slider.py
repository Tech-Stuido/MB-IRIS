import json
import socket
import time
import tkinter as tk

def request(data):
    with socket.create_connection(("127.0.0.1",8767),timeout=1) as s:
        s.sendall((json.dumps(data)+"\n").encode())
        with s.makefile("rb") as f:
            return json.loads(f.readline())

root=tk.Tk()
root.title("IRIS | CH6 base calibration")
root.geometry("650x420")
target=tk.IntVar(value=90)
armed=tk.BooleanVar(value=False)
status=tk.StringVar(value="Check clearance and reference before enabling.")
current=None
origin=goal=started=duration=0.0
running=False
locked=False
def stop():
    global running,locked
    running=False
    locked=True
    try:
        a=request({"command":"STOP"})
        status.set("STOP latched; PWM held." if a.get("stop_latched") else "Cut servo power.")
    except Exception:
        status.set("STOP not acknowledged. Cut servo power.")
def tick():
    global current,running
    if not running or locked:return
    if not armed.get():stop();return
    progress=1.0 if current is None else min(1.0,(time.monotonic()-started)/duration)
    eased=progress**3*(10-15*progress+6*progress**2)
    step=1500 if current is None else 5*round((origin+(goal-origin)*eased)/5)
    try:
        a=request({"command":"CALIBRATION_JOG","channel":6,"pulse_us":step})
        if a.get("status")!="calibration_jogged":raise RuntimeError(str(a))
        first=current is None
        current=step
        status.set(f"Commanded pulse: {current} us (not measured angle)")
        if first:
            running=False
            status.set("Reference initialized. Select target and press MOVE.")
        elif progress>=1:
            running=False
        else:
            root.after(50,tick)
    except Exception as e:
        stop()
        status.set("Motion locked. Cut power and inspect: "+str(e))
def start():
    global current,running,origin,goal,started,duration
    if locked or running or not armed.get():return
    try:
        a=request({"command":"PING"})
        if not (a.get("base_unloaded") and a.get("hardware_enabled") and a.get("calibration_channel")==6 and not a.get("stop_latched")):
            raise RuntimeError("CH6 bench not ready")
        current=a.get("last_jog_us")
        origin=1500 if current is None else current
        goal=1000+5*round(target.get()*200/180)
        duration=max(0.6,abs(goal-origin)*0.003)
        started=time.monotonic()
        running=True
        tick()
    except Exception as e:status.set(str(e))
tk.Label(root,text="CH6 — Base rotation",font=("Arial",22,"bold")).pack(pady=12)
tk.Label(root,text="Unloaded nominal range: 0–180 degrees (1000–2000 us)").pack()
tk.Scale(root,from_=0,to=180,resolution=1,orient="horizontal",length=540,variable=target).pack()
tk.Checkbutton(root,text="Horn/linkage removed; other servos unplugged; arm supported; cutoff ready",variable=armed).pack(pady=10)
tk.Button(root,text="MOVE",command=start,width=25).pack(pady=10)
tk.Button(root,text="STOP",command=stop,bg="red",fg="white",width=25).pack()
tk.Label(root,textvariable=status,wraplength=600).pack(pady=10)
def close():
    stop()
    root.destroy()
root.protocol("WM_DELETE_WINDOW",close)
root.mainloop()

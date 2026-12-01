import json
import socket
import tkinter as tk

def request(data):
    with socket.create_connection(("127.0.0.1",8767),timeout=1) as s:
        s.sendall((json.dumps(data)+"\n").encode())
        with s.makefile("rb") as f:
            return json.loads(f.readline())

root=tk.Tk()
root.title("IRIS | CH6 base calibration")
root.geometry("650x420")
target=tk.IntVar(value=1500)
armed=tk.BooleanVar(value=False)
status=tk.StringVar(value="Check clearance and reference before enabling.")
current=None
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
    if current==target.get():running=False;return
    step=1500 if current is None else current+max(-5,min(5,target.get()-current))
    try:
        a=request({"command":"CALIBRATION_JOG","channel":6,"pulse_us":step})
        if a.get("status")!="calibration_jogged":raise RuntimeError(str(a))
        first=current is None
        current=step
        status.set(f"Commanded pulse: {current} us (not measured angle)")
        if first:
            running=False
            status.set("Reference initialized. Select target and press MOVE.")
        else:
            root.after(80,tick)
    except Exception as e:
        stop()
        status.set("Motion locked. Cut power and inspect: "+str(e))
def start():
    global current,running
    if locked or running or not armed.get():return
    try:
        a=request({"command":"PING"})
        if not (a.get("base_bench") and a.get("hardware_enabled") and a.get("calibration_channel")==6 and not a.get("stop_latched")):
            raise RuntimeError("CH6 bench not ready")
        current=a.get("last_jog_us")
        running=True
        tick()
    except Exception as e:status.set(str(e))
tk.Label(root,text="CH6 — Base rotation",font=("Arial",22,"bold")).pack(pady=12)
tk.Label(root,text="Initial calibration window: 1475–1525 us").pack()
tk.Scale(root,from_=1475,to=1525,resolution=5,orient="horizontal",length=540,variable=target).pack()
tk.Checkbutton(root,text="Reference clearance verified; other servos unplugged; arm supported; cutoff ready",variable=armed).pack(pady=10)
tk.Button(root,text="MOVE",command=start,width=25).pack(pady=10)
tk.Button(root,text="STOP",command=stop,bg="red",fg="white",width=25).pack()
tk.Label(root,textvariable=status,wraplength=600).pack(pady=10)
def close():
    stop()
    root.destroy()
root.protocol("WM_DELETE_WINDOW",close)
root.mainloop()

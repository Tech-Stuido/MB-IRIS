import json, socket, time, tkinter as tk

def request(data):
    with socket.create_connection(("127.0.0.1",8767),timeout=2) as s:
        s.sendall((json.dumps(data)+"\n").encode())
        with s.makefile("rb") as f:
            return json.loads(f.readline())

root=tk.Tk()
root.title("IRIS | Dual shoulder bench")
root.geometry("650x420")
target=tk.IntVar(value=0)
armed=tk.BooleanVar(value=False)
status=tk.StringVar(value="Uncouple both servos before testing.")
display=tk.StringVar()
current=None
origin=goal=started=duration=0.0
running=False
locked=False
def update(*args):
    display.set(f"CH4: {90+target.get()}°   |   CH5: {180-target.get()}°")
target.trace_add("write",update)
update()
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
    if current is None:
        step=0
        progress=1.0
    else:
        progress=min(1.0,(time.monotonic()-started)/duration)
        eased=progress**3*(10-15*progress+6*progress**2)
        step=round(origin+(goal-origin)*eased,3)
    try:
        a=request({"command":"PAIR_JOG","angle":step,"uncoupled":True})
        if a.get("status")!="pair_jogged":raise RuntimeError(str(a))
        current=step
        status.set(f"Commanded shoulder: {current}° (not measured)")
        if progress>=1:
            running=False
            if current!=goal:status.set("Reference initialized. Press MOVE BOTH again.")
        else:
            root.after(40,tick)
    except Exception as e:
        stop()
        status.set("Motion locked. Cut power and inspect: "+str(e))
def start():
    global current,running,origin,goal,started,duration
    if locked or running or not armed.get():return
    try:
        a=request({"command":"PING"})
        if not a.get("pair_bench") or a.get("stop_latched"):raise RuntimeError("Pair bench not ready")
        current=a.get("pair_angle")
        origin=0 if current is None else current
        goal=target.get()
        duration=max(0.6,abs(goal-origin)/30)
        started=time.monotonic()
        running=True
        tick()
    except Exception as e:status.set(str(e))
tk.Label(root,text="Dual shoulder — one slider",font=("Arial",22,"bold")).pack(pady=12)
tk.Scale(root,from_=0,to=90,orient="horizontal",length=540,variable=target).pack()
tk.Label(root,textvariable=display,font=("Arial",18)).pack(pady=10)
tk.Checkbutton(root,text="Both horns removed / mechanically uncoupled; other servos unplugged; cutoff ready",variable=armed).pack()
tk.Button(root,text="MOVE BOTH",command=start,width=25).pack(pady=10)
tk.Button(root,text="STOP",command=stop,bg="red",fg="white",width=25).pack()
tk.Label(root,textvariable=status,wraplength=600).pack(pady=10)
def close():
    stop()
    root.destroy()
root.protocol("WM_DELETE_WINDOW",close)
root.mainloop()

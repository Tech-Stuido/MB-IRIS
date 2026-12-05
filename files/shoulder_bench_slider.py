"""Supervised unloaded CH4/CH5 servo bench slider. Run on the Dell over SSH forwarding."""
import json
import socket
import tkinter as tk
import argparse
parser = argparse.ArgumentParser()
parser.add_argument("channel", type=int, choices=[4, 5])
CHANNEL = parser.parse_args().channel

def request(command):
    with socket.create_connection(("127.0.0.1", 8767), timeout=2) as sock:
        sock.sendall((json.dumps(command) + "\n").encode())
        with sock.makefile("rb") as stream:
            return json.loads(stream.readline())

root = tk.Tk()
root.title(f"IRIS | CH{CHANNEL} unloaded shoulder test")
root.geometry("620x440")
status = tk.StringVar(value="Checking controller...")
target = tk.IntVar(value=0)
pair_info = tk.StringVar()
def servo_angle():
    return 90+target.get() if CHANNEL==4 else 180-target.get()
def update_pair(*_):
    pair_info.set(f"CH4: {90+target.get()}°    |    CH5: {180-target.get()}°")
target.trace_add("write",update_pair)
update_pair()
armed = tk.BooleanVar(value=False)
current = None
running = False
locked = False

def lock(message):
    global running, locked
    running = False
    locked = True
    status.set(message)
    move.config(state="disabled")
    scale.config(state="disabled")

def stop():
    lock("STOP requested.")
    try:
        ack = request({"command": "STOP"})
        status.set("STOP latched; PWM held." if ack.get("stop_latched") else str(ack))
    except Exception as exc:
        status.set("STOP not acknowledged. Cut servo power: " + str(exc))

def tick():
    global current, running
    if not running or locked:
        return
    if not armed.get():
        stop()
        return
    desired = 1000 + 5 * round(servo_angle() * 200 / 180)
    next_pulse = 1500 if current is None else desired
    if current == desired:
        running = False
        status.set(f"Target reached: {current} us (nominal, not measured).")
        return
    try:
        ack = request({"command":"CALIBRATION_JOG","channel":CHANNEL,"pulse_us":next_pulse})
        if ack.get("status") != "calibration_jogged":
            raise RuntimeError(ack.get("error", str(ack)))
        current = next_pulse
        status.set(f"Command acknowledged: {current} us | nominal {(current-1000)*180/1000:.1f}°")
        if current != desired:
            running = False
            status.set('Reference initialized. Press MOVE again to command selected angle.')
        else:
            running = False
    except Exception as exc:
        lock("Jog stopped. Inspect with servo power off: " + str(exc))

def start():
    global running, current
    if locked or running or not armed.get():
        return
    try:
        state = request({"command":"PING"})
        if not (state.get("shoulder_bench") is True and state.get("calibration_channel")==CHANNEL and state.get("calibration_mode") is True and state.get("stop_latched") is False):
            raise RuntimeError("Selected shoulder bench mode not ready.")
        current = state.get("last_jog_us")
        running = True
        tick()
    except Exception as exc:
        lock(str(exc))

tk.Label(root,text=f"CH{CHANNEL} — shoulder",font=("Arial",20,"bold")).pack(pady=12)
tk.Label(root,text="Logical shoulder angle • provisional mirrored mapping • unloaded only").pack()
scale = tk.Scale(root,from_=0,to=90,orient="horizontal",length=500,variable=target)
scale.pack(pady=12)
tk.Label(root,textvariable=pair_info,font=("Arial",16,"bold")).pack()
tk.Label(root,text=f"Only CH{CHANNEL} receives commands; paired output locked.").pack()
tk.Checkbutton(root,text="Horn removed, all other servos unplugged, cutoff accessible",variable=armed).pack()
move = tk.Button(root,text="MOVE TO TARGET",command=start,width=24)
move.pack(pady=6)
tk.Button(root,text="SELECT START (0°)",command=lambda:target.set(0)).pack()
tk.Button(root,text="STOP — latch",command=stop,bg="red",fg="white",width=24).pack(pady=6)
tk.Label(root,textvariable=status,wraplength=540).pack(pady=10)
def close():
    if running:
        stop()
    root.destroy()
root.protocol("WM_DELETE_WINDOW",close)
status.set("Select target and confirm isolated bench before MOVE.")
root.mainloop()

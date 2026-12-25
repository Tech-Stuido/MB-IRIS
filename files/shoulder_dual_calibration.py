#!/usr/bin/env python3
"""Uncoupled CH4/CH5 shoulder bench. Nominal 0–160 scale, not measured angles."""
import fcntl
import math
import os
from pathlib import Path
import tkinter as tk
from tkinter import messagebox

def pulses(angle):
    if not math.isfinite(angle) or not 0 <= angle <= 160:
        raise ValueError("Outside nominal scale")
    p = 1000 + 5 * round(angle * 200 / 160)
    return p, 3000-p

def main():
    lock = Path.home()/".cache"/"iris-learning-pca.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    lease = lock.open("a")
    fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
    blocked = {"iris_angle_sliders.py", "iris_pca9685_server.py",
               "iris_local_claw.py", "iris_manual_arm.py", "iris_live_sliders.py"}
    for proc in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            if int(proc.parent.name) == os.getpid():
                continue
            if any(Path(a).name in blocked for a in proc.read_bytes().decode(errors="replace").split("\0")[:5]):
                raise RuntimeError("Close existing servo controller first.")
        except (FileNotFoundError, PermissionError, ProcessLookupError):
            pass
    root = tk.Tk()
    root.title("IRIS | CH4 + CH5 unloaded calibration")
    root.geometry("660x420")
    target = tk.DoubleVar(value=80)
    armed = tk.BooleanVar(value=False)
    status = tk.StringVar(value="Power OFF. Remove both horns. Unplug other five servos.")
    pca = None
    stopped = False
    current = 80.0

    def write(angle):
        p4,p5 = pulses(angle)
        for ch,us in ((4,p4),(5,p5)):
            pca.channels[ch].duty_cycle = round(us*65535/20000)
        status.set(f"CH4 {angle:.1f} / CH5 {160-angle:.1f} nominal | {p4}/{p5} us")

    def stop():
        nonlocal stopped
        stopped = True
        scale.configure(state="disabled")
        init.configure(state="disabled")
        status.set("STOP: last PWM held. Switch off servo power.")

    def initialize():
        nonlocal pca
        if pca is not None or stopped or not armed.get():
            return
        if not messagebox.askyesno("Initialize", "Servo power OFF? Both horns removed, arm supported, all other servos unplugged, cutoff ready?"):
            return
        try:
            import board, busio
            from adafruit_pca9685 import PCA9685
            pca = PCA9685(busio.I2C(board.SCL,board.SDA))
            pca.frequency = 50
            write(current)
            init.configure(state="disabled")
            scale.configure(state="normal")
            status.set("Center PWM set (1500 us each). Restore power only with horns removed.")
        except Exception as exc:
            stop()
            status.set(str(exc)+" — switch off servo power.")

    def tick():
        nonlocal current
        if pca is not None and not stopped:
            if not armed.get():
                stop()
            else:
                try:
                    d = target.get()-current
                    if abs(d)>0.001:
                        nxt = current + max(-0.4,min(0.4,d))
                        write(nxt)
                        current = nxt
                except Exception as exc:
                    stop()
                    status.set(str(exc)+" — switch off servo power.")
        root.after(40,tick)

    tk.Label(root,text="CH4 + CH5 — one slider",font=("Arial",22,"bold")).pack(pady=12)
    tk.Label(root,text="0–160 nominal test scale • physical angles must be measured").pack()
    scale = tk.Scale(root,from_=0,to=160,resolution=1,variable=target,
                     orient="horizontal",length=560,state="disabled")
    scale.pack(pady=10)
    tk.Checkbutton(root,text="Both horns removed; other five servos unplugged; cutoff ready",
                   variable=armed).pack()
    init = tk.Button(root,text="Initialize center (power OFF)",command=initialize)
    init.pack(pady=10)
    tk.Button(root,text="STOP",command=stop,bg="red",fg="white",width=24).pack()
    tk.Label(root,textvariable=status,wraplength=610).pack(pady=12)
    def close():
        stop()
        root.destroy()
    root.protocol("WM_DELETE_WINDOW",close)
    root.after(40,tick)
    root.mainloop()

if __name__ == "__main__":
    import sys
    if "--self-test" in sys.argv:
        assert pulses(0)==(1000,2000)
        assert pulses(80)==(1500,1500)
        assert pulses(160)==(2000,1000)
        assert all(sum(pulses(a))==3000 for a in range(161))
        print("Nominal mapping checks passed; no hardware accessed.")
    else:
        main()

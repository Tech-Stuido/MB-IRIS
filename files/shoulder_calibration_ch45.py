#!/usr/bin/env python3
"""Isolated CH4/CH5 shoulder calibration; no normal-controller changes."""
import argparse
import json
import socket
import tkinter as tk
from tkinter import messagebox

def request(payload):
    with socket.create_connection(("127.0.0.1", 8767), timeout=2) as sock:
        sock.sendall((json.dumps(payload) + "\n").encode())
        with sock.makefile("rb") as stream:
            return json.loads(stream.readline())

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("channel", type=int, choices=(4, 5))
    ch = parser.parse_args().channel
    root = tk.Tk()
    root.title(f"IRIS | CH{ch} shoulder calibration")
    root.geometry("660x490")
    status = tk.StringVar(value="Power OFF. Isolate selected servo and remove both shoulder horns.")
    pulse = tk.IntVar(value=1500)
    armed = tk.BooleanVar(value=False)
    reference = None
    locked = False

    def check():
        state = request({"command":"PING"})
        if not (state.get("shoulder_bench") is True
                and state.get("calibration_channel") == ch
                and state.get("calibration_mode") is True
                and state.get("hardware_enabled") is True
                and state.get("stop_latched") is False
                and not state.get("pair_bench")
                and not state.get("unified_bench")):
            raise RuntimeError("Wrong server mode. Start isolated shoulder bench for selected channel.")
        return state

    def stop():
        nonlocal locked
        locked = True
        try:
            request({"command":"STOP"})
        except Exception:
            pass
        status.set("STOP — last PWM may remain active. Switch off servo power.")

    def jog(delta):
        nonlocal reference
        if locked or not armed.get():
            return
        try:
            state = check()
            if reference is None:
                if delta != 0:
                    status.set("Initialize reference first, with servo power OFF.")
                    return
                if not messagebox.askyesno("Reference", "Servo power OFF, horn removed, arm supported, other servos unplugged?"):
                    return
                value = 1500
            else:
                if state.get("last_jog_us") != reference:
                    raise RuntimeError("Server reference changed. Restart calibration.")
                value = max(1000, min(2000, reference + delta))
                if value == reference:
                    return
            reply = request({"command":"CALIBRATION_JOG","channel":ch,"pulse_us":value})
            if reply.get("status") != "calibration_jogged":
                raise RuntimeError(str(reply))
            reference = value
            pulse.set(value)
            status.set(f"CH{ch}: {value} us commanded. Physical angle must be measured.")
        except Exception as exc:
            stop()
            status.set(f"Locked: {exc}. Switch off servo power.")

    tk.Label(root,text=f"CH{ch} — Shoulder calibration",font=("Arial",22,"bold")).pack(pady=12)
    tk.Label(root,text="Target physical travel: up to 0–160 degrees; not assumed or automatic.").pack()
    tk.Label(root,textvariable=pulse,font=("Arial",28,"bold")).pack(pady=12)
    tk.Checkbutton(root,text="Both horns removed; only selected servo connected; cutoff ready",variable=armed).pack()
    tk.Button(root,text="Initialize 1500 us (power OFF)",command=lambda:jog(0)).pack(pady=8)
    row=tk.Frame(root); row.pack(pady=8)
    for delta in (-25,-5,5,25):
        tk.Button(row,text=f"{delta:+d} us",width=10,command=lambda d=delta:jog(d)).pack(side="left",padx=3)
    tk.Label(root,text="Measure actual shaft angle at each endpoint. Stop before binding or buzzing.",wraplength=610).pack(pady=8)
    tk.Button(root,text="STOP",bg="red",fg="white",command=stop,width=22).pack(pady=8)
    tk.Label(root,textvariable=status,wraplength=610).pack(pady=10)
    def close():
        stop()
        root.destroy()
    root.protocol("WM_DELETE_WINDOW",close)
    root.mainloop()

if __name__ == "__main__":
    main()

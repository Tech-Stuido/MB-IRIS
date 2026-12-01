"""Launch the existing real-hardware bench sliders without bypassing Pi gates."""
import pathlib
import subprocess
import sys
import tkinter as tk
from tkinter import ttk

ROOT=pathlib.Path(__file__).resolve().parent
root=tk.Tk()
root.title("IRIS | Physical joint controls")
root.geometry("680x470")
status=tk.StringVar(value="Start the matching isolated Pi mode before opening a slider.")
active=None
def launch(filename):
    global active
    if active is not None and active.poll() is None:
        status.set("STOP and close the current slider first.")
        return
    path=ROOT/filename
    if not path.is_file():
        status.set("Missing slider: "+filename)
        return
    active=subprocess.Popen([sys.executable,str(path)])
    status.set("Opened "+filename+" — use its STOP before switching.")
ttk.Label(root,text="IRIS — Real servo controls",font=("Arial",22,"bold")).pack(pady=12)
for label,filename in [
    ("CH6 Base","base_bench_slider.py"),
    ("CH4 + CH5 Shoulder","shoulder_pair_slider.py"),
    ("CH3 Elbow","ch3_bench_slider.py"),
    ("CH2 Wrist pitch","ch2_bench_slider.py"),
    ("CH1 Wrist rotation","wrist_bench_slider.py"),
    ("CH0 Gripper","gripper_bench_slider.py")]:
    ttk.Button(root,text=label,command=lambda f=filename:launch(f),width=40).pack(pady=5)
ttk.Label(root,textvariable=status,wraplength=620).pack(pady=10)
ttk.Label(root,text="Isolated unloaded commissioning only. Full assembled motion needs verified limits.",wraplength=620).pack()
def close():
    if active is not None and active.poll() is None:
        status.set("STOP and close the active slider before closing this launcher.")
        return
    root.destroy()
root.protocol("WM_DELETE_WINDOW",close)
root.mainloop()

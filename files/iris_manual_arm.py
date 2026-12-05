"""IRIS manual control. Six sliders, no AI or camera."""
import json
import math
import socket
import tkinter as tk
from tkinter import ttk, messagebox

JOINTS=[("base","Base", (6,)),("shoulder","Shoulder",(4,5)),
        ("elbow","Elbow",(3,)),("wrist_pitch","Wrist pitch",(2,)),
        ("wrist_rotation","Wrist rotation",(1,)),("gripper","Gripper",(0,))]

def request(command):
    with socket.create_connection(("127.0.0.1",8767),timeout=0.6) as sock:
        sock.sendall((json.dumps(command,allow_nan=False)+"\n").encode())
        with sock.makefile("rb") as stream:
            line=stream.readline(4097)
        if not line.endswith(b"\n") or len(line)>4096:
            raise ConnectionError("Invalid controller reply.")
        return json.loads(line)

def main():
    root=tk.Tk()
    root.title("IRIS | Manual control")
    root.geometry("780x610")
    status=tk.StringVar(value="Connecting...")
    values={}
    scales={}
    current={}
    bounds={}
    armed=False
    stopped=False
    busy=False
    connected=False
    ttk.Label(root,text="IRIS — Manual control",font=("Sans",24,"bold")).pack(pady=14)
    panel=ttk.Frame(root,padding=12)
    panel.pack(fill="x")
    for row,(name,label,channels) in enumerate(JOINTS):
        v=tk.DoubleVar(value=45)
        values[name]=v
        ttk.Label(panel,text=label+"  CH"+"/".join(map(str,channels)),font=("Sans",12)).grid(row=row,column=0,sticky="w",pady=6)
        scale=tk.Scale(panel,from_=0,to=90,resolution=0.5,orient="horizontal",length=480,variable=v,state="normal")
        scale.grid(row=row,column=1,sticky="ew")
        scales[name]=scale
    panel.columnconfigure(1,weight=1)
    def enable(state):
        for scale in scales.values():scale.configure(state=state)
    def stop():
        nonlocal stopped,armed,busy
        stopped=True
        armed=False
        busy=False
        enable("disabled")
        try:
            a=request({"command":"STOP"})
            status.set("STOP latched; PWM held." if a.get("stop_latched") else "STOP unconfirmed; use physical cutoff.")
        except Exception:
            status.set("STOP unconfirmed; use physical cutoff.")
    def connect():
        nonlocal connected,bounds
        if armed or stopped or busy:return
        connected=False
        arm_button.configure(state="disabled")
        enable("normal")
        try:
            a=request({"command":"PING"})
            if a.get("stop_latched"):raise ValueError("STOP latched. Restart Pi deliberately.")
            if a.get("calibration_mode") or a.get("unified_bench"):raise ValueError("Pi is in bench mode. Use normal assembled controller.")
            if not a.get("hardware_enabled"):raise ValueError("Pi hardware is OFF.")
            if not a.get("full_arm_ready") or not a.get("coordinated_motion_enabled"):raise ValueError("Assembled calibration is missing or coordinated motion is disabled.")
            limits=a.get("logical_limits",{})
            if set(limits)!=set(values):raise ValueError("Verified joint limits unavailable.")
            bounds=limits
            for name,scale in scales.items():
                lo,hi=bounds[name]
                scale.configure(from_=lo,to=hi)
                values[name].set((lo+hi)/2)
            connected=True
            arm_button.configure(state="normal")
            enable("normal")
            status.set("Set sliders to the actual supported starting pose. Press ARM once.")
        except Exception as e:
            status.set("PREVIEW ONLY — "+str(e))
    def send(pose):
        frame={str(ch):round(pose[name],3) for name,_,channels in JOINTS if name in pose for ch in channels}
        a=request({"command":"SET_ANGLES","angles":frame})
        if a.get("status")!="moved" or a.get("hardware_moved") is not True:
            raise RuntimeError(a.get("error",str(a)))
    def arm():
        nonlocal armed,current
        if not connected or stopped or armed or busy:return
        if not messagebox.askokcancel("Start manual control","Do the sliders match the actual starting pose, with the arm supported, clearance checked and physical cutoff ready?"):
            return
        pose={name:v.get() for name,v in values.items()}
        if not all(bounds[n][0]<=v<=bounds[n][1] for n,v in pose.items()):return
        try:
            send(pose)
            current=pose
            armed=True
            status.set("LIVE. Drag a slider and release to move that joint.")
        except Exception as e:
            stop()
            status.set("Arm failed; motion locked: "+str(e))
    def move(name):
        nonlocal busy
        if stopped or busy:return
        if not armed:
            if not connected:status.set("PREVIEW ONLY — "+name.replace("_"," ").title()+": "+str(values[name].get())+"°; no hardware command sent.")
            return
        origin=current[name]
        goal=values[name].get()
        if abs(goal-origin)<0.001:return
        lo,hi=bounds[name]
        if not lo<=goal<=hi:return
        count=max(15,math.ceil(abs(goal-origin)*2))
        index=0
        busy=True
        enable("disabled")
        def tick():
            nonlocal busy,index
            if stopped or not armed:return
            t=index/count
            f=t**3*(10-15*t+6*t*t)
            angle=origin+(goal-origin)*f
            try:
                send({name:angle})
                current[name]=angle
                if index>=count:
                    busy=False
                    enable("normal")
                    status.set(f"{name.replace('_',' ').title()}: commanded {goal:g} degrees (not measured).")
                else:
                    index+=1
                    root.after(50,tick)
            except Exception as e:
                stop()
                status.set("Motion locked; inspect hardware: "+str(e))
        tick()
    for name,scale in scales.items():
        scale.bind("<ButtonRelease-1>",lambda event,n=name:move(n))
        scale.bind("<KeyRelease>",lambda event,n=name:move(n))
    buttons=ttk.Frame(root)
    buttons.pack(pady=8)
    ttk.Button(buttons,text="CONNECT",command=connect).pack(side="left",padx=6)
    arm_button=ttk.Button(buttons,text="ARM",command=arm,state="disabled")
    arm_button.pack(side="left",padx=6)
    tk.Button(buttons,text="STOP",command=stop,bg="#b91c1c",fg="white",font=("Sans",14,"bold"),width=12).pack(side="left",padx=6)
    ttk.Label(root,textvariable=status,wraplength=720).pack(pady=10)
    ttk.Label(root,text="Shoulder: CH4 = 90 + s; CH5 = 180 − s. STOP holds PWM.",wraplength=720).pack()
    def close():
        if armed and not stopped:stop()
        root.destroy()
    root.protocol("WM_DELETE_WINDOW",close)
    root.after(100,connect)
    root.mainloop()

if __name__=="__main__":main()

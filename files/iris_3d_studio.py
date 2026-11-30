"""Local 3D joint console. No dependencies beyond Python/Tk. Hardware is isolated bench only."""
import tkinter as tk
from tkinter import ttk
import math
import socket
import json

PORT=8767
NAMES=["Gripper","Wrist rotation","Wrist pitch","Elbow","Shoulder A","Shoulder B","Base"]
root=tk.Tk()
root.title("MB-IRIS | 3D joint studio")
root.geometry("1080x760")
root.configure(bg="#101827")
angles=[90]*7
selected=tk.IntVar(value=4)
live=tk.BooleanVar(value=False)
armed=tk.BooleanVar(value=False)
status=tk.StringVar(value="Simulation — no hardware commands.")
angle=tk.IntVar(value=90)
yaw=0.65
pitch=0.35
locked=False
drag=None
hits=[]
side=tk.Frame(root,bg="#182437",padx=16,pady=16)
side.pack(side="right",fill="y")
canvas=tk.Canvas(root,bg="#101827",highlightthickness=0)
canvas.pack(side="left",expand=True,fill="both")

def request(cmd):
    with socket.create_connection(("127.0.0.1",PORT),timeout=2) as s:
        s.sendall((json.dumps(cmd)+"\n").encode())
        with s.makefile("rb") as f:
            return json.loads(f.readline())

def project(p):
    x,y,z=p
    u=x*math.cos(yaw)-z*math.sin(yaw)
    v=x*math.sin(yaw)+z*math.cos(yaw)
    scale=min(canvas.winfo_width()/440,canvas.winfo_height()/470)
    return (canvas.winfo_width()/2+u*scale,canvas.winfo_height()*.76-(y*math.cos(pitch)-v*math.sin(pitch))*scale,v*math.cos(pitch)+y*math.sin(pitch))

def box(center,size,color,rotation=0):
    cx,cy,cz=center
    sx,sy,sz=[v/2 for v in size]
    points=[]
    for x,y,z in [(-sx,-sy,-sz),(sx,-sy,-sz),(sx,sy,-sz),(-sx,sy,-sz),(-sx,-sy,sz),(sx,-sy,sz),(sx,sy,sz),(-sx,sy,sz)]:
        points.append(project((cx+x*math.cos(rotation)-y*math.sin(rotation),cy+x*math.sin(rotation)+y*math.cos(rotation),cz+z)))
    faces=[(0,1,2,3),(4,5,6,7),(0,1,5,4),(2,3,7,6),(1,2,6,5),(0,3,7,4)]
    for f in sorted(faces,key=lambda f:sum(points[i][2] for i in f)/4,reverse=True):
        canvas.create_polygon(*[v for i in f for v in points[i][:2]],fill=color,outline="#65778a",width=1)

def joint(p,ch):
    x,y,_=project(p)
    hits.append((x,y,ch))
    c="#f5b942" if selected.get()==ch else "#76c7dd"
    canvas.create_oval(x-9,y-9,x+9,y+9,fill=c,outline="#101827",width=2)
    canvas.create_text(x+14,y-15,text="CH"+str(ch),fill=c,anchor="w",font=("Arial",11,"bold"))

def draw(*_):
    canvas.delete("all")
    hits.clear()
    for i in range(-180,181,30):
        for a,b in [((i,0,-150),(i,0,150)),((-180,0,i),(180,0,i))]:
            canvas.create_line(*project(a)[:2],*project(b)[:2],fill="#253349")
    box((0,12,0),(130,24,105),"#43556a")
    box((0,42,0),(72,38,70),"#73869b")
    shoulder=(0,68,0)
    a=math.radians(angles[4])
    b=a+math.radians(angles[3]-90)
    c=b+math.radians(angles[2]-90)
    def advance(p,l,t):return (p[0]+l*math.cos(t),p[1]+l*math.sin(t),p[2])
    elbow=advance(shoulder,130,a)
    wrist=advance(elbow,105,b)
    tip=advance(wrist,50,c)
    for p,q,t,w in [(shoulder,elbow,a,27),(elbow,wrist,b,23),(wrist,tip,c,17)]:
        center=tuple((v+w)/2 for v,w in zip(p,q))
        length=math.dist(p,q)
        box(center,(length,w,w),"#c4d0df",t)
    box((0,68,-27),(48,48,30),"#324a65")
    box((0,68,27),(48,48,30),"#324a65")
    for z in (-15,15):
        p=advance(tip,19,c)
        box((p[0],p[1],z),(40,10,8),"#aebdce",c)
    for p,ch in [((0,25,0),6),((0,68,-27),4),((0,68,27),5),(elbow,3),(wrist,2),(advance(wrist,27,c),1),(tip,0)]:
        joint(p,ch)
    canvas.create_text(20,22,anchor="nw",text="MB-IRIS  /  DIGITAL MODEL",fill="#f1f5f9",font=("Arial",18,"bold"))
    canvas.create_text(20,53,anchor="nw",text="Schematic geometry • drag background to orbit • click joint to select",fill="#9eb1c6",font=("Arial",11))

def choose(ch):
    selected.set(ch)
    angle.set(angles[ch])
    joint_label.set(f"CH{ch} — {NAMES[ch]}")
    draw()

def press(e):
    global drag
    if hits:
        x,y,ch=min(hits,key=lambda p:(p[0]-e.x)**2+(p[1]-e.y)**2)
        if (x-e.x)**2+(y-e.y)**2<25**2:
            choose(ch)
            drag=None
            return
    drag=(e.x,e.y,yaw,pitch)

def orbit(e):
    global yaw,pitch
    if drag:
        x,y,y0,p0=drag
        yaw=y0+(e.x-x)*.012
        pitch=max(-.6,min(.85,p0+(e.y-y)*.008))
        draw()

def preview():
    angles[selected.get()]=angle.get()
    draw()
    status.set("Preview only — not a measured physical pose.")

def move():
    global locked
    ch=selected.get()
    if not live.get():
        preview()
        return
    if locked or not armed.get():
        status.set("Hardware locked or isolation confirmation missing.")
        return
    if ch not in (2,3,4,5):
        status.set("This channel is simulation only.")
        return
    try:
        state=request({"command":"PING"})
        flag={2:"ch2_bench",3:"ch3_bench",4:"shoulder_bench",5:"shoulder_bench"}[ch]
        if not (state.get(flag) is True and state.get("calibration_channel")==ch and state.get("hardware_enabled") is True and state.get("calibration_mode") is True and state.get("coordinated_motion_enabled") is False and state.get("stop_latched") is False):
            status.set("Selected isolated bench controller not ready.")
            return
        pulse=1000+5*round(angle.get()*200/180)
        if state.get("last_jog_us") is None:
            pulse=1500
            angle.set(90)
        ack=request({"command":"CALIBRATION_JOG","channel":ch,"pulse_us":pulse})
        if ack.get("status")!="calibration_jogged":
            raise RuntimeError(ack.get("error",str(ack)))
        angles[ch]=angle.get()
        draw()
        status.set(f"CH{ch}: {pulse} µs acknowledged. Shaft position not measured.")
    except Exception as e:
        locked=True
        status.set("Hardware locked: "+str(e)+". Cut servo power and inspect.")

def stop():
    global locked
    locked=True
    live.set(False)
    try:
        ack=request({"command":"STOP"})
        status.set("STOP latched; last PWM held." if ack.get("stop_latched") else "STOP not acknowledged; cut power.")
    except Exception as e:
        status.set("STOP not acknowledged; cut power. "+str(e))

joint_label=tk.StringVar(value="CH4 — Shoulder A")
ttk.Label(side,text="JOINT CONTROL",font=("Arial",16,"bold")).pack(anchor="w",pady=(0,12))
for ch,name in enumerate(NAMES):
    ttk.Button(side,text=f"CH{ch}  {name}",command=lambda ch=ch:choose(ch)).pack(fill="x",pady=2)
ttk.Label(side,textvariable=joint_label).pack(pady=(18,4))
ttk.Spinbox(side,from_=0,to=180,textvariable=angle,width=8,state="readonly").pack()
ttk.Button(side,text="− 5°",command=lambda:angle.set(max(0,angle.get()-5))).pack(fill="x",pady=2)
ttk.Button(side,text="+ 5°",command=lambda:angle.set(min(180,angle.get()+5))).pack(fill="x",pady=2)
ttk.Button(side,text="PREVIEW POSE",command=preview).pack(fill="x",pady=4)
ttk.Checkbutton(side,text="Enable isolated bench hardware",variable=live).pack(anchor="w")
ttk.Checkbutton(side,text="Horn removed; all other servos unplugged; cutoff ready",variable=armed).pack(anchor="w")
ttk.Button(side,text="MOVE SELECTED JOINT",command=move).pack(fill="x",pady=5)
tk.Button(side,text="STOP",bg="#bc303b",fg="white",command=stop).pack(fill="x",pady=5)
tk.Label(side,textvariable=status,wraplength=285,bg="#182437",fg="white",justify="left").pack(fill="x",pady=10)
canvas.bind("<Configure>",draw)
canvas.bind("<ButtonPress-1>",press)
canvas.bind("<B1-Motion>",orbit)
root.mainloop()

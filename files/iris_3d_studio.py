"""Local 3D joint console. No dependencies beyond Python/Tk. Hardware is isolated bench only."""
import tkinter as tk
from tkinter import ttk, filedialog
import math
import socket
import json

PORT=8767
NAMES=["Gripper","Wrist rotation","Wrist pitch","Elbow","Shoulder A","Shoulder B","Base"]
root=tk.Tk()
root.title("MB-IRIS | 3D joint studio")
root.geometry("1250x850")
root.minsize(900,650)
root.configure(bg="#101827")
angles=[45,90,75,45,90,180,90]
history=[]
zoom=1.0
faces=[]
labels=tk.BooleanVar(value=True)
connection=tk.StringVar(value="Controller: not checked")
pose_info=tk.StringVar()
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
style=ttk.Style(root)
style.theme_use("clam")
style.configure("TButton",background="#25364b",foreground="#e2e8f0",padding=5,borderwidth=0)
style.map("TButton",background=[("active","#3b526b")])
style.configure("TLabel",background="#182437",foreground="#e2e8f0")
style.configure("TCheckbutton",background="#182437",foreground="#e2e8f0")
style.map("TCheckbutton",background=[("active","#25364b")])
side=tk.Frame(root,bg="#182437",padx=16,pady=12)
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
    scale=zoom*min(canvas.winfo_width()/530,canvas.winfo_height()/540)
    return (canvas.winfo_width()/2+u*scale,canvas.winfo_height()*.72-(y*math.cos(pitch)-v*math.sin(pitch))*scale,v*math.cos(pitch)+y*math.sin(pitch))

def add(a,b): return tuple(x+y for x,y in zip(a,b))
def mul(a,k): return tuple(x*k for x in a)
def cross(a,b): return (a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0])
def unit(a):
    n=math.sqrt(sum(x*x for x in a))
    return mul(a,1/n) if n else (0,0,1)
def shade(color,k):
    return "#"+"".join(f"{max(0,min(255,round(int(color[i:i+2],16)*k))):02x}" for i in (1,3,5))
def face(points,color):
    p=[project(v) for v in points]
    normal=unit(cross(tuple(b-a for a,b in zip(points[0],points[1])),tuple(b-a for a,b in zip(points[0],points[2]))))
    light=unit((-0.35,0.85,0.48))
    factor=.57+.43*abs(sum(a*b for a,b in zip(normal,light)))
    faces.append((sum(v[2] for v in p)/len(p),[n for v in p for n in v[:2]],shade(color,factor)))
def transform(p,axes,local):
    for axis,value in zip(axes,local):p=add(p,mul(axis,value))
    return p
WORLD=((1,0,0),(0,1,0),(0,0,1))
def box(center,size,color,axes=WORLD):
    sx,sy,sz=[v/2 for v in size]
    points=[transform(center,axes,p) for p in [(-sx,-sy,-sz),(sx,-sy,-sz),(sx,sy,-sz),(-sx,sy,-sz),(-sx,-sy,sz),(sx,-sy,sz),(sx,sy,sz),(-sx,sy,sz)]]
    for f in [(0,3,2,1),(4,5,6,7),(0,1,5,4),(2,3,7,6),(1,2,6,5),(0,4,7,3)]:
        face([points[i] for i in f],color)
def cylinder(center,radius,length,axis,color):
    axis=unit(axis)
    u=unit(cross(axis,(0,1,0) if abs(axis[1])<.9 else (1,0,0)))
    v=cross(axis,u)
    rings=[]
    for sign in (-1,1):
        rings.append([add(add(center,mul(axis,sign*length/2)),add(mul(u,radius*math.cos(i*math.tau/16)),mul(v,radius*math.sin(i*math.tau/16)))) for i in range(16)])
    face(rings[0],color);face(rings[1],color)
    for i in range(16):
        j=(i+1)%16
        face([rings[0][i],rings[0][j],rings[1][j],rings[1][i]],color)
def joint(p,ch):
    x,y,_=project(p)
    hits.append((x,y,ch))
    c="#f7bd64" if selected.get()==ch else "#76c7dd"
    canvas.create_oval(x-9,y-9,x+9,y+9,fill=c,outline="#101827",width=2)
    if labels.get() or selected.get()==ch:
        canvas.create_text(x+13,y-15,text=f"CH{ch}  {angles[ch]}°",fill=c,anchor="w",font=("Arial",11,"bold"))

def draw(*_):
    canvas.delete("all");hits.clear();faces.clear()
    for i in range(-240,241,30):
        for a,b in [((i,0,-240),(i,0,240)),((-240,0,i),(240,0,i))]:
            canvas.create_line(*project(a)[:2],*project(b)[:2],fill="#26364a")
    base=math.radians(angles[6]-90)
    f=(math.cos(base),0,math.sin(base));up=(0,1,0);z=cross(f,up)
    def axes(t):return (add(mul(f,math.cos(t)),mul(up,math.sin(t))),add(mul(f,-math.sin(t)),mul(up,math.cos(t))),z)
    def advance(p,l,t):return add(p,mul(axes(t)[0],l))
    cylinder((0,9,0),69,18,up,"#394b61")
    cylinder((0,23,0),47,12,up,"#a8b7c7")
    box((0,42,0),(80,35,70),"#536b83",(f,up,z))
    shoulder=(0,65,0)
    a=math.radians(angles[4]-90);b=a+math.radians(angles[3]-90);c=b+math.radians(angles[2]-90)
    elbow=advance(shoulder,122,a);wrist=advance(elbow,105,b);roll=advance(wrist,32,c);tip=advance(wrist,58,c)
    for p,q,t,width in [(shoulder,elbow,a,30),(elbow,wrist,b,25),(wrist,tip,c,20)]:
        mid=mul(add(p,q),.5);length=math.dist(p,q); ax=axes(t)
        box(mid,(length-12,width,12),"#c9d5e3",ax)
        for side_sign in (-1,1):
            box(add(mid,mul(z,side_sign*14)),(length-8,11,7),"#e1e8ef",ax)
        for at in (.23,.77):
            cylinder(add(p,mul(tuple(y-x for x,y in zip(p,q)),at)),6,38,z,"#60778e")
    for p,rad in [(elbow,20),(wrist,15)]:
        cylinder(p,rad,43,z,"#3c536a");cylinder(add(p,mul(z,24)),rad*.55,5,z,"#c8d5e2")
    for ch,sign in [(4,-1),(5,1)]:
        p=add(shoulder,mul(z,sign*29))
        box(p,(47,47,30),"#263b51",(f,up,z))
        cylinder(add(p,mul(z,sign*17)),18,8,z,"#8fa7ba")
        t=math.radians(angles[ch])
        horn=add(p,mul(z,sign*23))
        box(advance(horn,12,t),(25,7,5),"#f2b85e",axes(t))
    axis,normal,depth=axes(c)
    twist=math.radians(angles[1]-90)
    n=add(mul(normal,math.cos(twist)),mul(depth,math.sin(twist)))
    d=cross(axis,n);tool_axes=(axis,n,d)
    cylinder(roll,18,16,axis,"#5d768c")
    box(tip,(28,38,34),"#d0dce6",tool_axes)
    gap=5+angles[0]/180*23
    for sign in (-1,1):
        p=add(add(tip,mul(axis,26)),mul(n,sign*gap))
        box(p,(43,9,15),"#dce4ec",tool_axes)
        box(add(add(p,mul(axis,17)),mul(n,-sign*5)),(9,13,15),"#8199ae",tool_axes)
    for _,coords,color in sorted(faces,key=lambda x:x[0],reverse=True):
        canvas.create_polygon(*coords,fill=color,outline="#394c60",width=1)
    for p,ch in [( (0,23,0),6),(add(shoulder,mul(z,-37)),4),(add(shoulder,mul(z,37)),5),(elbow,3),(wrist,2),(roll,1),(tip,0)]:
        joint(p,ch)
    canvas.create_text(24,22,anchor="nw",text="MB-IRIS  /  JOINT STUDIO",fill="#f1f5f9",font=("Arial",20,"bold"))
    canvas.create_text(24,58,anchor="nw",text="Drag joint to pose  •  drag background to orbit  •  wheel to zoom",fill="#a3b6ca",font=("Arial",11))
    canvas.create_text(24,canvas.winfo_height()-22,anchor="sw",text="SCHEMATIC MODEL   /   NOT SENSOR FEEDBACK",fill="#9eb1c6",font=("Arial",10,"bold"))
    pose_info.set("  ".join(f"{i}: {a}°" for i,a in enumerate(angles[:4]))+"\n"+"  ".join(f"{i}: {angles[i]}°" for i in range(4,7)))

def remember():
    history.append(angles.copy())
    if len(history)>50:history.pop(0)
def choose(ch):
    selected.set(ch);angle.set(angles[ch])
    joint_label.set(f"CH{ch} — {NAMES[ch]}")
    draw()
def set_pose(values):
    remember();angles[:]=values;choose(selected.get())
    status.set("Simulation pose only. No hardware command.")
def undo():
    if history:
        angles[:]=history.pop();choose(selected.get())
        status.set("Preview undo only.")
def press(e):
    global drag
    if hits:
        x,y,ch=min(hits,key=lambda p:(p[0]-e.x)**2+(p[1]-e.y)**2)
        if (x-e.x)**2+(y-e.y)**2<22**2:
            choose(ch);remember();drag=("joint",e.x,e.y,angles[ch],ch)
            return
    drag=("orbit",e.x,e.y,yaw,pitch)
def orbit(e):
    global yaw,pitch
    if not drag:return
    kind,x,y,a,b=drag
    if kind=="joint":
        angles[b]=max(0,min(180,round(a+(e.x-x-e.y+y)*.55)))
        angle.set(angles[b])
        status.set("Drag preview only. Apply selected joint for isolated hardware.")
    else:
        yaw=a+(e.x-x)*.012;pitch=max(-.65,min(.95,b+(e.y-y)*.008))
    draw()
def release(_):
    global drag
    drag=None
def zoom_by(factor):
    global zoom
    zoom=max(.55,min(2,zoom*factor));draw()
def view(y,p):
    global yaw,pitch,zoom
    yaw=y;pitch=p;zoom=1;draw()
def preview():
    remember();angles[selected.get()]=max(0,min(180,angle.get()));draw()
    status.set("Preview only — not a measured physical pose.")
def nudge(delta):
    angle.set(max(0,min(180,angle.get()+delta)));preview()
def check_connection():
    try:
        state=request({"command":"PING"})
        connection.set("Pi connected • CH"+str(state.get("calibration_channel"))+(" • STOP" if state.get("stop_latched") else " • bench" if state.get("calibration_mode") else " • not in bench"))
    except Exception as e:
        connection.set("Pi unavailable: "+str(e))
def shoulder_preview(value):
    # Proposed mirrored mounting, not a calibrated hardware mapping.
    value=max(0,min(90,int(float(value))))
    remember()
    angles[4]=90+value
    angles[5]=180-value
    choose(4)
    status.set(f"Shoulder {value}°: CH4 {angles[4]}°, CH5 {angles[5]}°. Preview only.")

def save_pose():
    file=filedialog.asksaveasfilename(defaultextension=".json",filetypes=[("Pose JSON","*.json")])
    if file:
        try:
            with open(file,"w") as f:json.dump({"angles":angles},f)
            status.set("Simulation pose saved.")
        except OSError as e:status.set(str(e))
def load_pose():
    file=filedialog.askopenfilename(filetypes=[("Pose JSON","*.json")])
    if file:
        try:
            with open(file) as f:values=json.load(f)["angles"]
            if not isinstance(values,list) or len(values)!=7 or any(type(a) is not int or not 0<=a<=180 for a in values):raise ValueError("Invalid pose.")
            set_pose(values)
        except (OSError,ValueError,KeyError,TypeError) as e:status.set(str(e))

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
        angles[ch]=round((pulse-1000)*180/1000)
        angle.set(angles[ch])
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
ttk.Label(side,text="JOINT CONTROL",font=("Arial",17,"bold")).pack(anchor="w",pady=(0,6))
ttk.Label(side,textvariable=connection,wraplength=300).pack(anchor="w")
ttk.Button(side,text="Check Pi connection",command=check_connection).pack(fill="x",pady=3)
for ch,name in enumerate(NAMES):
    ttk.Button(side,text=f"CH{ch}   {name}",command=lambda ch=ch:choose(ch)).pack(fill="x",pady=1)
ttk.Label(side,textvariable=joint_label,font=("Arial",12,"bold")).pack(pady=(9,3))
row=tk.Frame(side,bg="#182437");row.pack(fill="x")
ttk.Button(row,text="− 5°",command=lambda:nudge(-5)).pack(side="left",expand=True,fill="x")
ttk.Spinbox(row,from_=0,to=180,textvariable=angle,width=6,state="readonly",command=preview).pack(side="left",padx=5)
ttk.Button(row,text="+ 5°",command=lambda:nudge(5)).pack(side="left",expand=True,fill="x")
ttk.Label(side,textvariable=pose_info).pack(pady=6)
ttk.Label(side,text="PAIRED SHOULDER • PREVIEW",font=("Arial",11,"bold")).pack(anchor="w")
shoulder_value=tk.IntVar(value=0)
row=tk.Frame(side,bg="#182437");row.pack(fill="x")
ttk.Spinbox(row,from_=0,to=90,textvariable=shoulder_value,width=6,state="readonly",command=lambda:shoulder_preview(shoulder_value.get())).pack(side="left")
ttk.Button(row,text="Preview pair",command=lambda:shoulder_preview(shoulder_value.get())).pack(side="left",expand=True,fill="x")
ttk.Button(row,text="0°",command=lambda:(shoulder_value.set(0),shoulder_preview(0))).pack(side="left")
ttk.Label(side,text="CH4 = 90 + joint; CH5 = 180 − joint").pack(anchor="w")
ttk.Label(side,text="SIMULATION TOOLS",font=("Arial",11,"bold")).pack(anchor="w")
for group in [
    [("Neutral",lambda:set_pose([90]*7)),("Reach",lambda:set_pose([90,90,85,100,40,140,90])),("Park",lambda:set_pose([30,90,55,35,115,65,90]))],
    [("Undo",undo),("Save pose",save_pose),("Load pose",load_pose)],
    [("Front",lambda:view(0,.15)),("Side",lambda:view(math.pi/2,.15)),("Iso",lambda:view(.65,.35))],
    [("Zoom +",lambda:zoom_by(1.15)),("Zoom −",lambda:zoom_by(1/1.15)),("Reset view",lambda:view(.65,.35))]
]:
    row=tk.Frame(side,bg="#182437");row.pack(fill="x",pady=1)
    for title,callback in group:ttk.Button(row,text=title,command=callback).pack(side="left",expand=True,fill="x",padx=1)
ttk.Checkbutton(side,text="Show joint labels",variable=labels,command=draw).pack(anchor="w")
ttk.Label(side,text="HARDWARE  /  ISOLATED ONLY",font=("Arial",11,"bold")).pack(anchor="w",pady=(8,0))
ttk.Checkbutton(side,text="Enable isolated hardware",variable=live).pack(anchor="w")
ttk.Checkbutton(side,text="Horn off, all other servos unplugged",variable=armed).pack(anchor="w")
ttk.Label(side,text="Physical cutoff must be accessible. Pair locked.",wraplength=300).pack(anchor="w")
ttk.Button(side,text="APPLY SELECTED JOINT",command=move).pack(fill="x",pady=4)
tk.Button(side,text="STOP  •  LATCH",bg="#bc303b",activebackground="#e34d56",fg="white",font=("Arial",12,"bold"),command=stop,relief="flat").pack(fill="x",pady=3)
tk.Label(side,textvariable=status,wraplength=300,bg="#182437",fg="white",justify="left").pack(fill="x",pady=4)
canvas.bind("<Configure>",draw)
canvas.bind("<ButtonPress-1>",press)
canvas.bind("<B1-Motion>",orbit)
canvas.bind("<ButtonRelease-1>",release)
canvas.bind("<MouseWheel>",lambda e:zoom_by(1.12 if e.delta>0 else 1/1.12))
canvas.bind("<Button-4>",lambda e:zoom_by(1.12))
canvas.bind("<Button-5>",lambda e:zoom_by(1/1.12))
root.mainloop()

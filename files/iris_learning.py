#!/usr/bin/env python3
"""IRIS local ACT teaching and supervised control prototype.
Dell: run with the existing ACT Python 3.12 environment.
Pi: this file's small worker is launched automatically over SSH.
No motion on startup. Only commanded (not measured) servo positions are known.
"""
import argparse
import base64
import hashlib
import json
import math
import os
import random
import select
import shlex
import subprocess
import sys
import threading
import time
from pathlib import Path

# Logical order: CH0, CH1, CH2, CH3, CH4 (mirrors CH5), CH6.
LIMITS = ((0, 90), (0, 180), (0, 180), (0, 180), (90, 180), (0, 180))
REFERENCE = [45, 99, 90, 90, 90, 90]
STEP = (1., 1., 1., 1., 1., .5)
DT = .04
RECORD_DT = .2
MAX_FRAMES = 300

def pose(x):
    if not isinstance(x, (tuple, list)) or len(x) != 6:
        raise ValueError("Six logical joint targets required")
    y = []
    for v, (lo, hi) in zip(x, LIMITS):
        if type(v) not in (int, float) or not math.isfinite(v) or not lo <= v <= hi:
            raise ValueError("Target outside original nominal slider range")
        y.append(float(v))
    return y

def next_pose(q, goal):
    return [a + max(-s, min(s, b-a)) for a,b,s in zip(q,goal,STEP)]

def pulses(q):
    q = pose(q)
    shoulder = 1500 + 5 * round((q[4]-90)*100/90)
    return [1000+5*round(q[0]*200/90),
            *[1000+5*round(q[i]*200/180) for i in (1,2,3)],
            shoulder, 3500-shoulder, 1000+5*round(q[5]*200/180)]

def pi_worker():
    import fcntl
    lock_path = Path.home()/".cache"/"iris-learning-pca.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lease = lock_path.open("w")
    fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
    # The previous tools do not share our lock. Detect their known process names too.
    old = {"iris_pca9685_server.py", "iris_angle_sliders.py",
           "iris_local_claw.py", "iris_manual_arm.py", "iris_joint_console.py"}
    for f in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            if int(f.parent.name) == os.getpid():
                continue
            a = f.read_bytes().decode(errors="replace").split("\0")
            if a and Path(a[0]).name.startswith("python") and any(Path(i).name in old for i in a[1:5]):
                raise RuntimeError("Close the existing servo controller first")
        except (FileNotFoundError, PermissionError, ProcessLookupError):
            pass
    pca = None
    current = None
    latched = False
    last_write = 0.
    def write(q, initial=False):
        nonlocal last_write
        if not initial:
            time.sleep(max(0., DT-(time.monotonic()-last_write)))
        values = pulses(q)
        old_values = pulses(current) if current is not None else [None]*7
        for i, us in enumerate(values):
            if us != old_values[i]:
                pca.channels[i].duty_cycle = round(us*65535/20000)
        last_write = time.monotonic()
    for line in sys.stdin:
        try:
            msg = json.loads(line)
            op = msg["op"]
            if op == "hello":
                result = {"ok": True, "ready": pca is not None}
            elif op == "stop":
                latched = True
                result = {"ok": True, "stopped": True}
            elif latched:
                raise RuntimeError("STOP is latched; restart deliberately")
            elif op == "init":
                if pca is not None or msg.get("power_off_confirmed") is not True:
                    raise RuntimeError("Initialize once, with servo power off")
                q = pose(msg["pose"])
                import board
                import busio
                from adafruit_pca9685 import PCA9685
                pca = PCA9685(busio.I2C(board.SCL, board.SDA), address=0x40)
                pca.frequency = 50
                write(q, initial=True)
                current = q
                result = {"ok": True, "pose": current}
            elif op == "step":
                if current is None or pca is None:
                    raise RuntimeError("No starting reference")
                q = pose(msg["pose"])
                if any(abs(a-b)>s+1e-6 for a,b,s in zip(q,current,STEP)):
                    raise RuntimeError("Excessive motion increment")
                write(q)
                current = q
                result = {"ok": True, "pose": current}
            else:
                raise ValueError("Unknown command")
        except Exception as e:
            latched = True
            result = {"ok": False, "error": str(e)}
        print(json.dumps(result, allow_nan=False), flush=True)
    # On loss of the host, no more commands are accepted. PCA may hold PWM.
    lease.close()

class Bridge:
    def __init__(self, host):
        b64 = base64.b64encode(Path(__file__).read_bytes()).decode("ascii")
        script = "import base64;exec(compile(base64.b64decode("+repr(b64)+"),'iris-learning-worker','exec'))"
        remote = "cd ~/MB-IRIS && .venv/bin/python -u -c "+shlex.quote(script)+" --pi-worker"
        self.proc = subprocess.Popen(
            ["ssh","-T","-o","ConnectTimeout=8","-o","ServerAliveInterval=5",
             "-o","ServerAliveCountMax=2",host,remote],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
        self.buf = b""
        try:
            self.call("hello", timeout=60)
        except Exception:
            self.close()
            raise
    def call(self, op, timeout=3, **kwargs):
        self.proc.stdin.write((json.dumps({"op":op, **kwargs},allow_nan=False)+"\n").encode())
        end = time.monotonic()+timeout
        while b"\n" not in self.buf:
            left = end-time.monotonic()
            if left <= 0 or not select.select([self.proc.stdout],[],[],max(0,left))[0]:
                raise TimeoutError("Pi reply timed out; movement stopped")
            part = os.read(self.proc.stdout.fileno(), 4096)
            if not part:
                raise ConnectionError("Pi connection closed; check power and arm")
            self.buf += part
            if len(self.buf)>8192:
                raise ValueError("Invalid Pi reply")
        line,self.buf = self.buf.split(b"\n",1)
        result = json.loads(line)
        if not result.get("ok"):
            raise RuntimeError(result.get("error","Pi rejected command"))
        return result
    def close(self):
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=2)
        except Exception:
            self.proc.kill()
            self.proc.wait()

class Camera:
    def __init__(self, index):
        self.index=index
        self.lock=threading.Lock()
        self.rgb=None
        self.jpg=None
        self.stamp=0.
        self.done=threading.Event()
        self.thread=threading.Thread(target=self.loop,daemon=True)
        self.thread.start()
    def loop(self):
        import cv2
        while not self.done.is_set():
            cap=cv2.VideoCapture(self.index)
            if not cap.isOpened():
                cap.release()
                self.done.wait(2)
                continue
            cap.set(cv2.CAP_PROP_FRAME_WIDTH,640)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT,480)
            try:
                while not self.done.is_set():
                    ok,frame=cap.read()
                    if not ok:
                        break
                    rgb=cv2.cvtColor(cv2.resize(frame,(224,224)),cv2.COLOR_BGR2RGB)
                    ok,jpg=cv2.imencode(".jpg",frame)
                    if ok:
                        with self.lock:
                            self.rgb=rgb
                            self.jpg=jpg.tobytes()
                            self.stamp=time.monotonic()
                    self.done.wait(.06)
            finally:
                cap.release()
                with self.lock:
                    self.stamp=0.
    def snapshot(self):
        with self.lock:
            if self.rgb is None or time.monotonic()-self.stamp>1.5:
                raise RuntimeError("No fresh Dell camera image; check camera availability")
            return self.rgb.copy()
    def jpeg(self):
        with self.lock:
            if time.monotonic()-self.stamp>1.5:
                return None
            return self.jpg

class Learning:
    def __init__(self, directory, camera_index):
        import numpy as np
        self.np=np
        self.directory=directory
        self.directory.mkdir(parents=True,exist_ok=True)
        self.camera_index=camera_index
        self.lo=np.array([a for a,b in LIMITS],dtype=np.float32)
        self.hi=np.array([b for a,b in LIMITS],dtype=np.float32)
        self.model=None
    def norm(self, q):
        return (self.np.asarray(q,dtype=self.np.float32)-self.lo)*2/(self.hi-self.lo)-1
    def denorm(self, x):
        return (x+1)*(self.hi-self.lo)/2+self.lo
    def checkpoint(self,task):
        key=hashlib.sha256(task.encode()).hexdigest()[:24]
        return self.directory/("policy-"+key+".pt")
    def episodes(self,task):
        np=self.np
        out=[]
        for f in sorted(self.directory.glob("demo-*.npz")):
            with np.load(f,allow_pickle=False) as d:
                if str(d["task"].item())!=task or int(d["camera"].item())!=self.camera_index:
                    continue
                q=d["poses"].astype(np.float32)
                frames=d["frames"]
                if len(q)<10 or q.shape!=(len(frames),6) or frames.shape[1:]!=(224,224,3):
                    continue
                if not np.isfinite(q).all() or (q<self.lo).any() or (q>self.hi).any():
                    continue
                if float(np.ptp(q,axis=0).max())<2:
                    continue
                out.append((frames,q))
        return out
    def load(self):
        if self.model is not None:
            return
        import torch
        from lerobot.configs.types import PolicyFeature, FeatureType
        from lerobot.policies.act.configuration_act import ACTConfig
        from lerobot.policies.act.modeling_act import ACTPolicy
        torch.set_num_threads(6)
        cfg=ACTConfig(
            device="cpu", chunk_size=10, n_action_steps=3,
            input_features={
                "observation.state":PolicyFeature(type=FeatureType.STATE,shape=(6,)),
                "observation.images.iris":PolicyFeature(type=FeatureType.VISUAL,shape=(3,224,224)),
            },
            output_features={"action":PolicyFeature(type=FeatureType.ACTION,shape=(6,))},
            vision_backbone="resnet18", pretrained_backbone_weights=None,
            dim_model=128, n_heads=4, dim_feedforward=512,
            n_encoder_layers=2, n_decoder_layers=1, use_vae=False,
        )
        torch.manual_seed(42)
        m=ACTPolicy(cfg).to("cpu").eval()
        self.torch=torch
        self.head=m
        self.image_key="observation.images.iris"
        self.model=m
    def batch(self,rgb,q,task):
        t=self.torch
        return {self.image_key:t.from_numpy(rgb.copy()).permute(2,0,1)[None].float()/255.,
                "observation.state":t.tensor(self.norm(q))[None]}
    def actions(self,frame,q,task,seed=None):
        t=self.torch
        if seed is not None:
            t.manual_seed(seed)
        self.model.eval()
        self.model.reset()
        with t.inference_mode():
            a=self.model.predict_action_chunk(self.batch(frame,q,task))[0].float().cpu().numpy()
        if a.ndim!=2 or a.shape[1]!=6 or not self.np.isfinite(a).all():
            raise RuntimeError("Invalid model prediction")
        return a
    def load_head(self,task,require_approved=False):
        self.load()
        file=self.checkpoint(task)
        if not file.exists():
            if require_approved:
                raise RuntimeError("Record successful demonstrations and train this exact task first")
            self.model=None
            self.load()
            return None
        saved=self.torch.load(file,map_location="cpu",weights_only=True)
        if saved.get("task")!=task or saved.get("camera")!=self.camera_index or saved.get("version")!=1:
            raise RuntimeError("Checkpoint belongs to a different setup")
        if require_approved and not saved.get("approved"):
            raise RuntimeError("Offline validation did not pass; more demonstrations/training required")
        self.head.load_state_dict(saved["head"])
        return saved
    def train(self,task,report,cancel):
        np=self.np
        episodes=self.episodes(task)
        if len(episodes)<5:
            raise RuntimeError("Need at least 5 successful moving demonstrations, with one reserved for validation")
        report("Preparing compact local ACT; arm is holding position")
        prior=self.load_head(task)
        t=self.torch
        before={k:v.detach().clone() for k,v in self.head.state_dict().items()}
        self.model.train()
        opt=t.optim.AdamW(self.head.parameters(),lr=1e-4)
        rng=random.Random(42+int((prior or {}).get("updates",0)))
        updates=150
        train_set=episodes[:-1]
        for n in range(updates):
            if cancel():
                self.head.load_state_dict(before)
                return
            frames,q=rng.choice(train_set)
            i=rng.randrange(len(q)-1)
            size=int(self.model.config.chunk_size)
            inds=np.arange(i+1,i+1+size)
            batch=self.batch(frames[i],q[i],task)
            batch["action"]=t.tensor(self.norm(q[np.minimum(inds,len(q)-1)]))[None]
            batch["action_is_pad"]=t.tensor(inds>=len(q))[None]
            opt.zero_grad(set_to_none=True)
            loss,_=self.model.forward(batch)
            if not t.isfinite(loss):
                self.head.load_state_dict(before)
                raise RuntimeError("Nonfinite training loss")
            loss.backward()
            t.nn.utils.clip_grad_norm_(self.head.parameters(),1.)
            opt.step()
            report(f"Learning from camera + joints: update {n+1}/{updates}, loss {loss.item():.4f}")
        report("Checking predicted angles on held-out demonstration; no motion")
        frames,q=episodes[-1]
        errors=[]
        for j,i in enumerate(sorted(set([0,len(q)//2,max(0,len(q)-4)]))):
            if cancel():
                self.head.load_state_dict(before)
                return
            count=min(3,len(q)-i-1)
            a=self.actions(frames[i],q[i],task,seed=100+j)[:count]
            errors.append(np.abs(self.denorm(a)-q[i+1:i+1+count]).ravel())
        e=np.concatenate(errors)
        mean,maximum=float(e.mean()),float(e.max())
        approved=mean<=4 and maximum<=10
        # Never replace a previously qualified checkpoint with a failed update.
        if prior and prior.get("approved") and not approved:
            self.head.load_state_dict(before)
            report(f"Update rejected (held-out error {mean:.1f} degrees); previous checkpoint kept")
            return
        saved={"version":1,"task":task,"camera":self.camera_index,
               "head":self.head.state_dict(),"updates":int((prior or {}).get("updates",0))+updates,
               "approved":approved,"mean_error":mean,"max_error":maximum}
        file=self.checkpoint(task)
        tmp=file.with_suffix(".tmp")
        t.save(saved,tmp)
        os.replace(tmp,file)
        report(f"Learning saved. Held-out error {mean:.1f} degrees mean, {maximum:.1f} max. "+
               ("Offline check passed; supervised AI test available." if approved else
                "Not yet qualified for motor control. Add varied correct demos and learn again."))

class App:
    def __init__(self,host,index,directory):
        self.host=host
        self.camera=Camera(index)
        self.learning=Learning(directory,index)
        self.directory=directory
        self.lock=threading.RLock()
        self.halt=threading.Event()
        self.done=threading.Event()
        self.phase="setup"
        self.status="Match the sliders to the supported arm's starting pose, servo power OFF."
        self.bridge=None
        self.q=REFERENCE.copy()
        self.target=self.q.copy()
        self.frames=[]
        self.poses=[]
        self.task=""
        self.last_record=0.
        self.last_ui=time.monotonic()
        self.generation=0
        self.job=None
        threading.Thread(target=self.tick,daemon=True).start()
    def note(self,s):
        with self.lock:
            if not self.halt.is_set():
                self.status=s
    def initialize(self,msg):
        with self.lock:
            if self.phase!="setup" or self.halt.is_set() or msg.get("confirm") is not True:
                raise RuntimeError("Set starting pose with servo power off")
            q=pose(msg["pose"])
            self.phase="initializing"
            self.status="Starting Pi worker; enter SSH password in the launch terminal if asked."
        b=None
        try:
            b=Bridge(self.host)
            with self.lock:
                if self.halt.is_set():
                    raise RuntimeError("Initialization cancelled")
                self.bridge=b
                b.call("init",pose=q,power_off_confirmed=True)
                self.q=q
                self.target=q.copy()
                self.last_ui=time.monotonic()
                self.phase="manual"
                self.status="PWM staged. Verify alignment, support arm, then restore servo power."
        except Exception:
            if b:
                b.close()
            self.halt.set()
            with self.lock:
                self.bridge=None
                self.phase="stopped"
            raise
    def tick(self):
        while not self.done.is_set():
            started=time.monotonic()
            try:
                if self.bridge and not self.halt.is_set() and self.phase!="initializing" and started-self.last_ui>5:
                    self.stop()
                    with self.lock:
                        self.status="Interface heartbeat lost; STOP latched, last PWM held."
                with self.lock:
                    if not self.halt.is_set() and self.bridge and self.phase in ("manual","recording","ai"):
                        new=next_pose(self.q,self.target)
                        if new!=self.q:
                            self.bridge.call("step",pose=new)
                            self.q=new
                        if self.phase=="recording" and started-self.last_record>=RECORD_DT:
                            self.frames.append(self.camera.snapshot())
                            self.poses.append(self.q.copy())
                            self.last_record=started
                            if len(self.frames)>=MAX_FRAMES:
                                self.phase="review"
                                self.target=self.q.copy()
                                self.status="Recording full. Save successful demonstration or discard."
            except Exception as e:
                self.stop()
                with self.lock:
                    self.status="Motion stopped: "+str(e)
            self.done.wait(max(.001,DT-(time.monotonic()-started)))
    def stop(self):
        self.halt.set()
        with self.lock:
            self.generation+=1
            self.phase="stopped"
            self.target=self.q.copy()
            self.status="STOP latched; last PWM held. Use physical power cutoff if needed."
            if self.bridge:
                try:
                    self.bridge.call("stop")
                except Exception:
                    self.status="STOP acknowledgement unavailable. Use physical power cutoff."
    def state(self):
        self.last_ui=time.monotonic()
        with self.lock:
            return {"phase":self.phase,"status":self.status,"pose":self.q,"target":self.target,
                    "camera":self.camera.jpeg() is not None,"frames":len(self.frames),
                    "demos":len(list(self.directory.glob("demo-*.npz"))),
                    "busy":bool(self.job and self.job.is_alive())}
    def task_text(self,msg):
        task=str(msg.get("task","")).strip()
        if not task or len(task)>250:
            raise ValueError("Enter a task, up to 250 characters")
        return task
    def dispatch(self,op,msg):
        if op=="stop":
            self.stop()
            return
        if op=="init":
            self.initialize(msg)
            return
        with self.lock:
            if self.halt.is_set():
                raise RuntimeError("STOP is latched; restart deliberately")
            if op=="target":
                if self.phase not in ("manual","recording"):
                    raise RuntimeError("Manual motion unavailable")
                self.target=pose(msg["pose"])
            elif op=="record":
                if self.phase!="manual":
                    raise RuntimeError("Manual mode required")
                self.camera.snapshot()
                self.task=self.task_text(msg)
                self.frames=[]
                self.poses=[]
                self.last_record=0.
                self.phase="recording"
                self.status="Recording camera and commanded angles. Demonstrate the complete task."
            elif op in ("save","discard"):
                if self.phase not in ("recording","review"):
                    raise RuntimeError("No demonstration in progress")
                self.phase="manual"
                self.target=self.q.copy()
                if op=="save":
                    np=self.learning.np
                    if len(self.frames)<10 or np.ptp(np.asarray(self.poses),axis=0).max()<2:
                        self.status="Demo too short or no motion; not saved."
                    else:
                        file=self.directory/f"demo-{time.time_ns()}.npz"
                        np.savez_compressed(file,frames=np.stack(self.frames),
                            poses=np.asarray(self.poses,dtype=np.float32),task=self.task,
                            camera=self.camera.index,fps=5)
                        self.status="Successful demonstration saved. Record another or select Learn."
                else:
                    self.status="Demonstration discarded."
                self.frames=[]
                self.poses=[]
            elif op=="takeover":
                if self.phase!="ai":
                    raise RuntimeError("AI is not running")
                self.generation+=1
                self.phase="manual"
                self.target=self.q.copy()
                self.status="Manual control restored. Record a corrected demonstration to adapt."
            elif op in ("train","ai"):
                if self.phase!="manual" or (self.job and self.job.is_alive()):
                    raise RuntimeError("Finish the current operation first")
                task=self.task_text(msg)
                self.target=self.q.copy()
                if op=="ai":
                    self.camera.snapshot()
                    if msg.get("confirm") is not True:
                        raise RuntimeError("Supervised physical trial confirmation required")
                self.generation+=1
                gen=self.generation
                self.phase="training" if op=="train" else "ai"
                self.status="Starting "+op
                self.job=threading.Thread(target=self.run_job,args=(op,task,gen),daemon=True)
                self.job.start()
            else:
                raise ValueError("Unknown operation")
    def cancelled(self,gen):
        return self.halt.is_set() or self.generation!=gen
    def run_job(self,op,task,gen):
        try:
            if op=="train":
                self.learning.train(task,self.note,lambda:self.cancelled(gen))
            else:
                self.ai_loop(task,gen)
        except Exception as e:
            self.note("AI/learning paused: "+str(e))
        finally:
            with self.lock:
                if not self.cancelled(gen):
                    self.phase="manual"
                    self.target=self.q.copy()
    def ai_loop(self,task,gen):
        L=self.learning
        np=L.np
        self.note("Loading the validated task policy")
        L.load_head(task,require_approved=True)
        episodes=L.episodes(task)
        if len(episodes)<3:
            raise RuntimeError("Training demonstrations are missing")
        all_q=np.concatenate([q for _,q in episodes])
        starts=np.stack([q[0] for _,q in episodes])
        with self.lock:
            if np.max(np.abs(starts-np.asarray(self.q)),axis=1).min()>5:
                raise RuntimeError("Move manually near a demonstrated starting pose first")
        # Short closed-loop bursts. No unattended exploration or self-labeling.
        for _ in range(30):
            if self.cancelled(gen):
                return
            frame=self.camera.snapshot()
            with self.lock:
                q=self.q.copy()
            self.note("ACT is seeing the scene and predicting the next movement")
            a=L.actions(frame,q,task)
            if self.cancelled(gen):
                return
            fresh=self.camera.snapshot()
            if np.abs(fresh.astype(np.float32)-frame.astype(np.float32)).mean()>18:
                self.note("Scene changed while thinking; observing again")
                continue
            for row in a[:3]:
                if self.cancelled(gen):
                    return
                self.camera.snapshot()
                if (np.abs(row)>1.001).any():
                    raise RuntimeError("Prediction outside normalized joint range")
                target=L.denorm(row)
                with self.lock:
                    if self.cancelled(gen):
                        return
                    now=np.asarray(self.q)
                    if (np.abs(target-now)>np.array([6,6,6,6,6,3])).any():
                        raise RuntimeError("Predicted jump too large; demonstrate the correction")
                    if (target<all_q.min(axis=0)-.5).any() or (target>all_q.max(axis=0)+.5).any():
                        raise RuntimeError("Prediction outside the taught motion envelope")
                    if np.max(np.abs(all_q-target),axis=1).min()>4:
                        raise RuntimeError("Prediction too far from a taught joint pose")
                    self.target=pose([float(v) for v in target])
                    self.status="Executing short learned movement; supervise and take over if needed"
                until=time.monotonic()+1.5
                while time.monotonic()<until and not self.cancelled(gen):
                    with self.lock:
                        if max(abs(x-y) for x,y in zip(self.q,self.target))<.01:
                            break
                    time.sleep(.04)
                else:
                    if self.cancelled(gen):
                        return
                    raise RuntimeError("Movement timeout")
                time.sleep(.12)
            # Always acquire a new image before another predicted burst.
        self.note("Supervised trial finished. Verify result; record corrections to improve.")

PAGE=r"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>IRIS Learning</title><style>
*{box-sizing:border-box}body{font:16px system-ui;background:#101722;color:#e9edf3;margin:20px auto;max-width:1100px;padding:0 14px}
h1{margin:0 0 6px}small{color:#aab6c5}main{display:grid;grid-template-columns:1fr 1fr;gap:20px;margin-top:16px}
section{background:#1d2938;padding:16px;border-radius:14px}img{width:100%;aspect-ratio:4/3;object-fit:contain;background:#080d13}
.row{display:grid;grid-template-columns:140px 1fr 55px;gap:8px;align-items:center;margin:13px 0}
input[type=range]{width:100%;accent-color:#60d0d0}input[type=text]{width:100%;padding:10px;font:inherit}
button{padding:10px 13px;border:0;border-radius:8px;font:inherit;font-weight:650;margin:4px;background:#bce9e7;color:#102129}
button:disabled{opacity:.35}#stop{background:#b62436;color:white;font-size:22px;width:100%}
#status{min-height:55px;white-space:pre-wrap;color:#f4d69c}#counts{color:#b6c7d7}
@media(max-width:760px){main{grid-template-columns:1fr}}
</style></head><body><h1>IRIS — local learning</h1><small>ACT · camera-guided demonstration learning · task names select separate policies · six logical axes / seven servos</small>
<main><section><img id="camera" alt="Dell camera"><p id="counts"></p><label>Skill name (select the same name for recording, learning and running)</label><input id="task" type="text" maxlength="250" value="Pick up the object">
<div><button id="record">Record demo</button><button id="save">Save successful demo</button><button id="discard">Discard</button></div>
<div><button id="train">Learn / update</button><button id="ai">AI control</button><button id="takeover">Take manual control</button></div>
<p id="status">Starting...</p><button id="stop">STOP — hold last position</button></section>
<section><div id="rows"></div><button id="init">Set starting angles (power OFF)</button>
<p><small>Angles are commanded, not measured. CH4/CH5 remain mirrored. Support the arm and keep a physical servo power cutoff accessible.</small></p>
</section></main><script>
const token="__TOKEN__", names=["Gripper","Wrist rotation","Wrist pitch","Elbow","Shoulder A","Shoulder B","Base"],
lo=[0,0,0,0,90,90,0],hi=[90,180,180,180,180,180,180],init=[45,99,90,90,90,180,90];
const rows=[],vals=[],status=document.getElementById("status");let phase="setup",pending=false,dirty=false,localError="";
function element(id){return document.getElementById(id)}
function logical(){return [0,1,2,3,4,6].map(i=>Number(rows[i].value))}
function display(){rows.forEach((s,i)=>vals[i].textContent=s.value+"°")}
function setPose(q){const p=[q[0],q[1],q[2],q[3],q[4],270-q[4],q[5]];rows.forEach((s,i)=>s.value=p[i]);display()}
for(let i=0;i<7;i++){
 const d=document.createElement("div");d.className="row";
 const l=document.createElement("label");l.textContent="CH"+i+" "+names[i];
 const s=document.createElement("input");s.type="range";s.min=lo[i];s.max=hi[i];s.step=".5";s.value=init[i];
 const v=document.createElement("span");d.append(l,s,v);element("rows").append(d);rows.push(s);vals.push(v);
 s.oninput=()=>{if(i===4)rows[5].value=270-Number(s.value);if(i===5)rows[4].value=270-Number(s.value);display();if(phase==="manual"||phase==="recording")dirty=true};
}
display();
async function api(op,data={}){
 const r=await fetch("/"+op,{method:"POST",headers:{"Content-Type":"application/json","X-IRIS-Token":token},body:JSON.stringify(data)});
 const j=await r.json();if(!r.ok)throw Error(j.error);return j;
}
async function act(op,extra={}){
 localError="";
 try{await api(op,Object.assign({task:element("task").value},extra))}catch(e){localError=e.message;status.textContent=localError}
}
element("init").onclick=()=>{if(confirm("Servo power OFF, arm supported, starting angles match actual arm, physical cutoff ready?"))act("init",{confirm:true,pose:logical()})};
for(const op of ["record","save","discard","train","takeover","stop"])element(op).onclick=()=>act(op);
element("ai").onclick=()=>{if(confirm("Supervise continuously. Clear the workspace, support the arm as needed, and keep the physical power cutoff ready. Start a short learned trial?"))act("ai",{confirm:true})};
setInterval(async()=>{
 if(pending||!dirty||!(phase==="manual"||phase==="recording"))return;
 pending=true;dirty=false;
 try{await api("target",{pose:logical()})}catch(e){localError=e.message}
 finally{pending=false}
},80);
let polling=false;
setInterval(async()=>{
 if(polling)return;polling=true;
 try{
 const r=await fetch("/status",{cache:"no-store",headers:{"X-IRIS-Token":token}}),d=await r.json();
 if(d.phase!==phase){phase=d.phase;dirty=false;if(phase!=="setup")setPose(d.target)}
 if(!["setup","manual","recording"].includes(phase))setPose(d.pose);
 rows.forEach(s=>s.disabled=!["setup","manual","recording"].includes(phase));
 element("init").disabled=phase!=="setup";
 element("record").disabled=phase!=="manual"||!d.camera;
 element("save").disabled=!["recording","review"].includes(phase);
 element("discard").disabled=element("save").disabled;
 element("train").disabled=phase!=="manual"||d.busy;
 element("ai").disabled=phase!=="manual"||d.busy||!d.camera;
 element("takeover").disabled=phase!=="ai";
 element("counts").textContent=(d.camera?"Camera live":"Camera unavailable")+" · saved demos: "+d.demos+" · recorded frames: "+d.frames+" · "+phase;
 status.textContent=localError||d.status;
 }catch(e){status.textContent="Application connection lost; use physical cutoff if needed"}
 finally{polling=false}
},250);
window.addEventListener("pagehide",()=>{fetch("/stop",{method:"POST",keepalive:true,headers:{"Content-Type":"application/json","X-IRIS-Token":token},body:"{}"}).catch(()=>{})});
const img=element("camera");function refresh(){img.src="/frame.jpg?t="+Date.now()}
img.onload=()=>setTimeout(refresh,140);img.onerror=()=>setTimeout(refresh,1000);refresh();
</script></body></html>"""

def main():
    if "--pi-worker" in sys.argv:
        pi_worker()
        return
    parser=argparse.ArgumentParser()
    parser.add_argument("--pi",default="genos@genos.local")
    parser.add_argument("--camera",type=int,default=0)
    parser.add_argument("--port",type=int,default=18769)
    parser.add_argument("--self-test",action="store_true")
    parser.add_argument("--ai-test",action="store_true")
    args=parser.parse_args()
    if args.self_test:
        assert pulses(REFERENCE)==[1500,1550,1500,1500,1500,2000,1500]
        for a in range(90,181):
            q=REFERENCE.copy();q[4]=a
            p=pulses(q);assert p[4]+p[5]==3500
            assert 1500<=p[4]<=2000 and 1500<=p[5]<=2000
        assert next_pose(REFERENCE,[90,180,180,180,180,180])==[46,100,91,91,91,90.5]
        try:
            pose([0,0,0,0,0,0])
        except ValueError:
            pass
        else:
            raise AssertionError("Invalid shoulder angle was accepted")
        print("Mapping, mirrored shoulder, speed and input validation checks passed.")
        return
    if args.ai_test:
        import tempfile
        import numpy as np
        with tempfile.TemporaryDirectory() as d:
            L=Learning(Path(d),args.camera)
            L.load()
            frame=np.zeros((224,224,3),dtype=np.uint8)
            batch=L.batch(frame,REFERENCE,"test")
            t=L.torch
            batch["action"]=t.zeros(1,10,6)
            batch["action_is_pad"]=t.zeros(1,10,dtype=t.bool)
            L.model.train()
            loss,_=L.model(batch)
            assert t.isfinite(loss)
            loss.backward()
            a=L.actions(frame,REFERENCE,"test")
            assert a.shape==(10,6)
            print("ACT forward, backward and inference passed; parameters:",sum(p.numel() for p in L.model.parameters()))
        return
    os.environ.setdefault("HF_HUB_OFFLINE","1")
    import secrets
    import webbrowser
    from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
    token=secrets.token_urlsafe(32)
    data=Path.home()/"IRIS-ACT"/"iris_learning_data"
    data.mkdir(parents=True,exist_ok=True)
    app=App(args.pi,args.camera,data)
    class Handler(BaseHTTPRequestHandler):
        def send(self,status,body,ctype="application/json"):
            if not isinstance(body,bytes):
                body=json.dumps(body,allow_nan=False).encode()
            self.send_response(status)
            self.send_header("Content-Type",ctype)
            self.send_header("Content-Length",str(len(body)))
            self.send_header("Cache-Control","no-store")
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError,ConnectionResetError):
                pass
        def do_GET(self):
            path=self.path.split("?",1)[0]
            if path=="/":
                self.send(200,PAGE.replace("__TOKEN__",token).encode(),"text/html; charset=utf-8")
            elif path=="/status":
                if self.headers.get("X-IRIS-Token")!=token:
                    self.send(403,{"error":"Local interface token required"})
                    return
                self.send(200,app.state())
            elif path=="/frame.jpg":
                frame=app.camera.jpeg()
                self.send(200,frame,"image/jpeg") if frame else self.send(503,{"error":"Camera unavailable"})
            else:
                self.send(404,{"error":"Not found"})
        def do_POST(self):
            if self.headers.get("X-IRIS-Token")!=token:
                self.send(403,{"error":"Local interface token required"})
                return
            try:
                n=int(self.headers.get("Content-Length","0"))
                if not 1<=n<=4096:
                    raise ValueError("Invalid request length")
                msg=json.loads(self.rfile.read(n))
                app.dispatch(self.path.lstrip("/"),msg)
                self.send(200,{"ok":True})
            except Exception as e:
                self.send(400,{"error":str(e)})
        def log_message(self,*args):
            pass
    server=ThreadingHTTPServer(("127.0.0.1",args.port),Handler)
    url=f"http://127.0.0.1:{args.port}"
    print("IRIS Learning:",url,flush=True)
    print("Keep this terminal open. Close other servo controllers before starting.",flush=True)
    webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.stop()
        app.done.set()
        app.camera.done.set()
        if app.bridge:
            app.bridge.close()
        server.server_close()

if __name__=="__main__":
    main()

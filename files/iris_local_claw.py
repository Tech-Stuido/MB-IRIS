"""Local YOLO detection for a stationary, guarded gripper test bench.

No downloads, network requests or actuator access. Detection is not a safety sensor.
Only an explicitly selected object class is eligible; ambiguous detections hold.
"""
import os
import threading
from functools import lru_cache
from pathlib import Path
import cv2
import numpy as np

_LOCK=threading.Lock()
_MODEL=None
WEIGHTS=Path(os.environ.get("IRIS_YOLO_WEIGHTS",str(Path.home()/".config/mb-iris/yolo11n.pt")))

@lru_cache(maxsize=4)
def detect(data):
    global _MODEL
    if not WEIGHTS.is_file():
        raise RuntimeError("Local YOLO weights missing. Install the model using the IRIS local vision setup command.")
    image=cv2.imdecode(np.frombuffer(data,dtype=np.uint8),cv2.IMREAD_COLOR)
    if image is None: raise ValueError("Invalid camera image")
    with _LOCK:
        if _MODEL is None:
            from ultralytics import YOLO
            _MODEL=YOLO(str(WEIGHTS),task="detect")
        result=_MODEL.predict(image,device="cpu",imgsz=640,conf=.35,verbose=False)[0]
        h,w=image.shape[:2]
        boxes=[]
        for box in result.boxes:
            x1,y1,x2,y2=box.xyxy[0].tolist()
            boxes.append({"label":str(result.names[int(box.cls[0])]),"confidence":round(float(box.conf[0]),3),
                          "box":[max(0,min(1,v)) for v in (x1/w,y1/h,x2/w,y2/h)]})
    return boxes

def inspect_local(before,after,zone,label):
    if not isinstance(zone,list) or len(zone)!=4 or any(type(v) not in (float,int) or not 0<=v<=1 for v in zone):
        raise ValueError("Select a valid gripping area.")
    x1,y1,x2,y2=zone
    if x2-x1<.03 or y2-y1<.03: raise ValueError("Gripping area too small.")
    if label not in ("sports ball","bottle","cup","apple","orange","toy","cell phone"):
        raise ValueError("Select a supported test object.")
    earlier,current=detect(before),detect(after)
    out={"action":"hold","observation":"No unambiguous approaching target.","boxes":current,"zone":zone}
    # Detection of people is a veto, never a guarantee that hands are absent.
    if any(b["label"]=="person" or b["label"] in ("cat","dog") for b in earlier+current):
        out["observation"]="Person or animal detected; holding."
        return out
    def eligible(boxes):
        return [b for b in boxes if b["label"]==label and b["confidence"]>=.65]
    a,b=eligible(earlier),eligible(current)
    if len(a)!=1 or len(b)!=1:return out
    def center(box):
        q=box["box"];return ((q[0]+q[2])/2,(q[1]+q[3])/2)
    p,q=center(a[0]),center(b[0])
    z=np.array([(x1+x2)/2,(y1+y2)/2])
    dp,dq=np.linalg.norm(np.array(p)-z),np.linalg.norm(np.array(q)-z)
    inside=x1<=q[0]<=x2 and y1<=q[1]<=y2
    was_inside=x1<=p[0]<=x2 and y1<=p[1]<=y2
    approaching=dp-dq>.015
    if inside and not was_inside and approaching:
        out.update(action="close",observation="Selected target entered the grip zone.")
    elif not inside and approaching:
        out.update(action="open",observation="Selected target approaching the grip zone.")
    return out

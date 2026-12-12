#!/usr/bin/env python3
"""Offline color or ArUco tracking and analytic IK for the digital IRIS only."""
import argparse
import math
import time
from pathlib import Path
from collections import deque
import cv2
import numpy as np
import rclpy
from sensor_msgs.msg import JointState

NAMES=["base_rotation","shoulder","elbow","wrist_pitch","wrist_roll","gripper_joint"]
LOW=np.array([-1.57,-.52,-2.,-1.39,-1.57,0.])
HIGH=np.array([1.57,2.1,2.,1.57,1.57,.025])
HOME=np.array([0.,.85,-.5,0.,0.,.012])
# Centers of four reference stickers on a flat table, relative to base origin.
REF={0:(.08,-.15),1:(.38,-.15),2:(.38,.15),3:(.08,.15)}
TARGET=4
L1=math.hypot(.205,.055)
ALPHA=math.atan2(-.055,.205)
L2=.138
TOOL=.027+.043+.087
HEIGHT=.110

def fk(q):
    _,s,e,w,_,_=q
    a=s+ALPHA
    b=s+e
    c=b+w
    p=np.array([0.,HEIGHT])
    elbow=p+L1*np.array([math.cos(a),math.sin(a)])
    wrist=elbow+L2*np.array([math.cos(b),math.sin(b)])
    tip=wrist+TOOL*np.array([math.cos(c),math.sin(c)])
    return np.array([p,elbow,wrist,tip])

def clearance(q):
    p=fk(q)
    # Basic table clearance only; NOT full self/scene collision checking.
    return np.min(p[:,1])>=.035

def solve(x,y,z,current):
    r=math.hypot(x,y)
    base=math.atan2(y,x)
    candidates=[]
    # Try downward approach orientations, prefer vertical.
    for phi in np.linspace(-math.pi/2,-math.pi/4,16):
        u=r-TOOL*math.cos(phi)
        v=z-HEIGHT-TOOL*math.sin(phi)
        c=(u*u+v*v-L1*L1-L2*L2)/(2*L1*L2)
        if not -1<=c<=1:continue
        for delta in (math.acos(c),-math.acos(c)):
            a=math.atan2(v,u)-math.atan2(L2*math.sin(delta),L1+L2*math.cos(delta))
            s=a-ALPHA
            e=delta+ALPHA
            w=phi-s-e
            q=np.array([base,s,e,w,current[4],.012])
            if np.any(q<LOW) or np.any(q>HIGH):continue
            if not all(clearance(current+(q-current)*t) for t in np.linspace(0,1,35)):continue
            score=np.linalg.norm(q[:5]-current[:5])+.35*abs(phi+math.pi/2)
            candidates.append((score,q))
    return min(candidates,key=lambda p:p[0])[1] if candidates else None

def detect(detector,frame):
    corners,ids,_=detector.detectMarkers(cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY))
    found={}
    if ids is not None:
        cv2.aruco.drawDetectedMarkers(frame,corners,ids)
        for marker,pts in zip(ids.flatten(),corners):
            found[int(marker)]=np.asarray(pts).reshape(4,2).mean(axis=0)
    return found

def target_xy(found):
    if not all(i in found for i in (*REF,TARGET)):return None
    src=np.float32([found[i] for i in REF])
    if not cv2.isContourConvex(src.astype(np.int32).reshape(-1,1,2)) or abs(cv2.contourArea(src))<1500:return None
    dst=np.float32(list(REF.values()))
    H=cv2.getPerspectiveTransform(src,dst)
    if not np.all(np.isfinite(H)):return None
    point=cv2.perspectiveTransform(np.float32([[found[TARGET]]]),H)[0,0]
    x,y=map(float,point)
    if not (math.isfinite(x) and math.isfinite(y) and .08<=x<=.38 and -.15<=y<=.15):return None
    return np.array([x,y])

def color_target(frame,color,previous=None,workspace=None):
    hsv=cv2.cvtColor(frame,cv2.COLOR_BGR2HSV)
    ranges={"red":[((0,110,80),(10,255,255)),((170,110,80),(179,255,255))],
            "green":[((38,100,65),(85,255,255))],
            "blue":[((95,110,65),(135,255,255))],
            "yellow":[((19,120,100),(35,255,255))]}
    mask=np.zeros(frame.shape[:2],dtype=np.uint8)
    for lo,hi in ranges[color]:
        mask=cv2.bitwise_or(mask,cv2.inRange(hsv,np.array(lo),np.array(hi)))
    kernel=np.ones((5,5),np.uint8)
    mask=cv2.morphologyEx(mask,cv2.MORPH_OPEN,kernel)
    mask=cv2.morphologyEx(mask,cv2.MORPH_CLOSE,kernel)
    h,w=mask.shape
    if workspace is None:return None
    polygon=np.zeros_like(mask)
    cv2.fillConvexPoly(polygon,np.asarray(workspace,np.int32),255)
    roi=cv2.bitwise_and(mask,polygon)
    H=cv2.getPerspectiveTransform(np.float32(workspace),np.float32(list(REF.values())))
    def project(u,v):
        return cv2.perspectiveTransform(np.float32([[[u,v]]]),H)[0,0].astype(float)
    contours,_=cv2.findContours(roi,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
    cv2.polylines(frame,[np.asarray(workspace,np.int32)],True,(220,220,220),1)
    valid=[c for c in contours if 500<=cv2.contourArea(c)<=.25*w*h]
    if not valid:return None
    if previous is not None:
        def distance(c):
            m=cv2.moments(c)
            if m["m00"]<=0:return float("inf")
            u,v=m["m10"]/m["m00"],m["m01"]/m["m00"]
            p=project(u,v)
            return float(np.linalg.norm(p-previous))
        c=min(valid,key=distance)
        if distance(c)>.065:return None
    else:c=max(valid,key=cv2.contourArea)
    m=cv2.moments(c)
    if m["m00"]<=0:return None
    u,v=m["m10"]/m["m00"],m["m01"]/m["m00"]
    x0,y0,bw,bh=cv2.boundingRect(c)
    cv2.rectangle(frame,(x0,y0),(x0+bw,y0+bh),(0,255,0),2)
    cv2.circle(frame,(int(u),int(v)),5,(0,255,0),-1)
    point=project(u,v)
    return point if np.all(np.isfinite(point)) and .08<=point[0]<=.38 and -.15<=point[1]<=.15 else None

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--camera",type=int,default=0)
    parser.add_argument("--mode",choices=["color","markers"],default="color")
    parser.add_argument("--color",choices=["red","green","blue","yellow"],default="red")
    args=parser.parse_args()
    detector=None
    if args.mode=="markers":
        detector=cv2.aruco.ArucoDetector(cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50),cv2.aruco.DetectorParameters())
    camera=cv2.VideoCapture(args.camera)
    if not camera.isOpened():raise SystemExit("Cannot open camera. Try --camera 1.")
    camera.set(cv2.CAP_PROP_BUFFERSIZE,1)
    camera.set(cv2.CAP_PROP_FRAME_WIDTH,640)
    camera.set(cv2.CAP_PROP_FRAME_HEIGHT,480)
    rclpy.init(args=[])
    node=rclpy.create_node("iris_marker_follow")
    pub=node.create_publisher(JointState,"/iris_model/joint_states",10)
    q=HOME.copy()
    stable=None
    history=deque(maxlen=9)
    missing=0
    trajectory=None
    planned_xy=None
    last_plan=0.
    following=True
    points=[]
    workspace=None
    mapping=Path.home()/'.config/mb-iris/table_mapping.npz'
    window='IRIS Camera'
    cv2.namedWindow(window)
    def click(event,x,y,flags,param):
        nonlocal workspace,trajectory,planned_xy
        if args.mode!='color' or event!=cv2.EVENT_LBUTTONDOWN or workspace is not None:return
        points.append((x,y))
        if len(points)==4:
            p=np.float32(points)
            if cv2.isContourConvex(p.astype(np.int32).reshape(-1,1,2)) and abs(cv2.contourArea(p))>2000:
                workspace=p
                mapping.parent.mkdir(parents=True,exist_ok=True)
                np.savez(mapping,points=p,camera=args.camera,size=frame.shape[:2])
            else:points.clear()
            trajectory=None
            planned_xy=None
    cv2.setMouseCallback(window,click)
    first=True
    try:
        while rclpy.ok():
            ok,frame=camera.read()
            if not ok:break
            now=time.monotonic()
            if first:
                first=False
                if args.mode=="color" and mapping.exists():
                    try:
                        with np.load(mapping,allow_pickle=False) as saved:
                            p=saved["points"]
                            if (int(saved["camera"])==args.camera and tuple(saved["size"])==frame.shape[:2]
                                and p.shape==(4,2) and np.all(np.isfinite(p))
                                and np.all(p>=0) and np.all(p<np.array([frame.shape[1],frame.shape[0]]))
                                and cv2.isContourConvex(p.astype(np.int32).reshape(-1,1,2))
                                and abs(cv2.contourArea(p))>2000):
                                workspace=p.astype(np.float32)
                    except (OSError,ValueError,KeyError):pass
            if args.mode=="color":
                xy=color_target(frame,args.color,stable if missing<8 else None,workspace)
                status="Show a "+args.color+" object"
                if workspace is None:
                    labels=["near right","far right","far left","near left"]
                    status="Click table corner: "+labels[len(points)]
                    for i,p in enumerate(points):
                        cv2.circle(frame,p,5,(0,255,255),-1)
                        cv2.putText(frame,str(i+1),p,cv2.FONT_HERSHEY_SIMPLEX,.5,(0,255,255),1)
            else:
                xy=target_xy(detect(detector,frame))
                status="Show reference tags 0-3 and target 4"
            if xy is None:
                missing+=1
                history.clear()
                trajectory=None
                planned_xy=None
                if missing>=8:stable=None
            else:
                missing=0
                history.append(xy)
                stable=np.median(np.asarray(history),axis=0)
                status=f"Table X={stable[0]*100:.1f} Y={stable[1]*100:.1f} cm"
                settled=len(history)==history.maxlen and np.max(np.linalg.norm(np.asarray(history)-stable,axis=1))<.012
                if following:
                    if trajectory is not None:
                        origin,goal,started,duration=trajectory
                        t=min(1.,(now-started)/duration)
                        f=t*t*t*(10.-15.*t+6.*t*t)
                        candidate=origin+(goal-origin)*f
                        if clearance(candidate):q=candidate
                        else:trajectory=None
                        if t>=1.:trajectory=None
                        status+=" | moving"
                    elif settled and now-last_plan>=.5 and (planned_xy is None or np.linalg.norm(stable-planned_xy)>.015):
                        last_plan=now
                        planned_xy=stable.copy()
                        goal=solve(*stable,.08,q)
                        if goal is not None:
                            duration=max(.8,1.875*float(np.max(np.abs(goal[:5]-q[:5])))/.35)
                            trajectory=(q.copy(),goal,now,duration)
                            status+=" | planned"
                        else:status+=" | unreachable"
                    else:status+=" | waiting for stable target" if not settled else " | holding"
                else:status+=" | paused"
            msg=JointState()
            msg.header.stamp=node.get_clock().now().to_msg()
            msg.name=NAMES
            msg.position=q.tolist()
            pub.publish(msg)
            cv2.putText(frame,"IRIS | DIGITAL ARM ONLY",(10,24),cv2.FONT_HERSHEY_SIMPLEX,.6,(255,255,255),2)
            cv2.putText(frame,status,(10,50),cv2.FONT_HERSHEY_SIMPLEX,.48,(0,255,180),1)
            cv2.putText(frame,"SPACE pause | R reset table | Q quit",(10,74),cv2.FONT_HERSHEY_SIMPLEX,.5,(255,255,255),1)
            cv2.imshow("IRIS Camera",frame)
            key=cv2.waitKey(1)&255
            if key in (ord("q"),27):break
            if key==32:
                following=not following
                trajectory=None
                planned_xy=None
                history.clear()
            if key==ord("r") and args.mode=="color":
                workspace=None
                points.clear()
                history.clear()
                stable=None
                trajectory=None
                planned_xy=None
                mapping.unlink(missing_ok=True)
            rclpy.spin_once(node,timeout_sec=0)
    finally:
        camera.release()
        cv2.destroyAllWindows()
        node.destroy_node()
        if rclpy.ok():rclpy.shutdown()

if __name__=="__main__":main()

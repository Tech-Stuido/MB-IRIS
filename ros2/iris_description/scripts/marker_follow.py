#!/usr/bin/env python3
"""Offline color or ArUco tracking and analytic IK for the digital IRIS only."""
import argparse
import math
import time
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

def color_target(frame,color,previous=None):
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
    # Approximate virtual workspace; not a calibrated camera-to-robot transform.
    left,right=int(.15*w),int(.85*w)
    top,bottom=int(.20*h),int(.90*h)
    roi=np.zeros_like(mask)
    roi[top:bottom,left:right]=mask[top:bottom,left:right]
    contours,_=cv2.findContours(roi,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
    cv2.rectangle(frame,(left,top),(right,bottom),(220,220,220),1)
    valid=[c for c in contours if 500<=cv2.contourArea(c)<=.25*w*h]
    if not valid:return None
    if previous is not None:
        def distance(c):
            m=cv2.moments(c)
            if m["m00"]<=0:return float("inf")
            u,v=m["m10"]/m["m00"],m["m01"]/m["m00"]
            p=np.array([.12+.22*(bottom-v)/(bottom-top),.12-.24*(u-left)/(right-left)])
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
    # Camera image top is farther away, image right is robot's right (-Y).
    return np.array([.12+.22*(bottom-v)/(bottom-top),
                     .12-.24*(u-left)/(right-left)])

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
    samples=0
    missing=0
    goal=None
    planned_xy=None
    last_plan=0.
    following=True
    last=time.monotonic()
    try:
        while rclpy.ok():
            ok,frame=camera.read()
            if not ok:break
            now=time.monotonic()
            dt=min(.08,max(0.,now-last))
            last=now
            if args.mode=="color":
                xy=color_target(frame,args.color,stable if missing<8 else None)
                status="Show a "+args.color+" object inside the rectangle"
            else:
                xy=target_xy(detect(detector,frame))
                status="Show reference tags 0-3 and target 4"
            if xy is None:
                missing+=1
                samples=0
                goal=None
                planned_xy=None
                if missing>=8:stable=None
            else:
                missing=0
                if stable is None:
                    stable=xy.copy()
                    samples=1
                else:
                    error=xy-stable
                    # Filter camera noise; retain the target identity through short dropouts.
                    stable+=.20*error
                    samples+=1
                status=f"{'Approx.' if args.mode=='color' else 'Target'} X={stable[0]*100:.1f} Y={stable[1]*100:.1f} cm"
                if following and samples>=5:
                    changed=planned_xy is None or np.linalg.norm(stable-planned_xy)>.012
                    if changed and now-last_plan>=.25:
                        last_plan=now
                        goal=solve(*stable,.08,q)
                        planned_xy=stable.copy()
                    if goal is not None:
                        delta=goal-q
                        # Common interpolation fraction retains the planned joint-space segment.
                        max_delta=float(np.max(np.abs(delta[:5])))
                        fraction=min(1.,.35*dt/max(1e-9,max_delta),3.*dt)
                        next_q=q+fraction*delta
                        if clearance(next_q):q=next_q
                        else:goal=None
                        status+=" | holding" if max_delta<.005 else " | tracking"
                    else:status+=" | unreachable"
                elif not following:status+=" | paused"
                else:status+=" | acquiring"
            msg=JointState()
            msg.header.stamp=node.get_clock().now().to_msg()
            msg.name=NAMES
            msg.position=q.tolist()
            pub.publish(msg)
            cv2.putText(frame,"IRIS | DIGITAL ARM ONLY",(10,24),cv2.FONT_HERSHEY_SIMPLEX,.6,(255,255,255),2)
            cv2.putText(frame,status,(10,50),cv2.FONT_HERSHEY_SIMPLEX,.48,(0,255,180),1)
            cv2.putText(frame,"SPACE pause/resume | Q quit",(10,74),cv2.FONT_HERSHEY_SIMPLEX,.5,(255,255,255),1)
            cv2.imshow("IRIS Camera",frame)
            key=cv2.waitKey(1)&255
            if key in (ord("q"),27):break
            if key==32:
                following=not following
                goal=None
                planned_xy=None
                samples=0
            rclpy.spin_once(node,timeout_sec=0)
    finally:
        camera.release()
        cv2.destroyAllWindows()
        node.destroy_node()
        if rclpy.ok():rclpy.shutdown()

if __name__=="__main__":main()

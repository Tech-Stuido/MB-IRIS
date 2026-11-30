"""Conservative image-space motion measurement for an isolated servo bench.

This estimates tracked feature displacement, not joint angle or proof of servo motion.
Camera or background motion can invalidate the estimate.
"""
import cv2
import numpy as np

def measure_motion(before_jpeg, after_jpeg):
    def gray(data):
        im=cv2.imdecode(np.frombuffer(data,dtype=np.uint8),cv2.IMREAD_GRAYSCALE)
        if im is None: raise ValueError("Invalid camera frame")
        return im
    a,b=gray(before_jpeg),gray(after_jpeg)
    if a.shape!=b.shape: return {"valid":False,"reason":"Frame dimensions changed"}
    pts=cv2.goodFeaturesToTrack(a,maxCorners=160,qualityLevel=.02,minDistance=7)
    if pts is None or len(pts)<12: return {"valid":False,"reason":"Insufficient trackable features"}
    nxt,ok,_=cv2.calcOpticalFlowPyrLK(a,b,pts,None)
    if nxt is None or ok is None: return {"valid":False,"reason":"Tracking failed"}
    back,ok2,_=cv2.calcOpticalFlowPyrLK(b,a,nxt,None)
    if back is None or ok2 is None: return {"valid":False,"reason":"Reverse tracking failed"}
    p=pts.reshape(-1,2);q=nxt.reshape(-1,2)
    mask=(ok.ravel()==1)&(ok2.ravel()==1)&(np.linalg.norm(back.reshape(-1,2)-p,axis=1)<1.0)
    p,q=p[mask],q[mask]
    if len(p)<12:return {"valid":False,"reason":"Too few consistent tracks"}
    delta=q-p
    drift=np.median(delta,axis=0)
    residual=np.linalg.norm(delta-drift,axis=1)
    if np.linalg.norm(drift)>2.0:return {"valid":False,"reason":"Possible camera or scene shift"}
    return {"valid":True,"tracked_features":int(len(p)),
            "median_scene_shift_px":round(float(np.linalg.norm(drift)),2),
            "p90_local_displacement_px":round(float(np.percentile(residual,90)),2),
            "note":"Image feature displacement only; no joint identity, angle or physical movement verified."}

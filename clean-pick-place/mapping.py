"""Automatic camera pose from the existing 7x5 ChArUco board."""
import json
from pathlib import Path
import numpy as np
import cv2

def intrinsics(c):
    data=json.loads(Path(c["intrinsics_file"]).expanduser().read_text())
    K=np.asarray(data["camera_matrix"],dtype=float)
    dist=np.asarray(data["dist_coeffs"],dtype=float)
    size=tuple(data["resolution"])
    if K.shape!=(3,3) or not np.isfinite(K).all() or min(K[0,0],K[1,1])<=0 or not np.isfinite(dist).all():
        raise ValueError("Invalid camera intrinsics")
    return K,dist,size

def capture(c):
    K,dist,size=intrinsics(c)
    cap=cv2.VideoCapture(c["camera_index"])
    try:
        cap.set(cv2.CAP_PROP_FRAME_WIDTH,size[0])
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT,size[1])
        for _ in range(12):
            ok,frame=cap.read()
        if not ok: raise ValueError("Camera unavailable")
        if (frame.shape[1],frame.shape[0])!=size:
            raise ValueError(f"Camera resolution must match calibration: {size}")
    finally:
        cap.release()
    return frame,K,dist

def world_points(board_points, origin_mm, yaw_deg, z):
    origin=np.asarray(origin_mm,dtype=float)/1000
    a=np.deg2rad(float(yaw_deg))
    rotation=np.array([[np.cos(a),-np.sin(a)],[np.sin(a),np.cos(a)]])
    pts=np.asarray(board_points,dtype=float).reshape(-1,3)
    if origin.shape!=(2,) or not np.isfinite(origin).all() or not np.isfinite(a):
        raise ValueError("Measure the board origin and orientation first")
    return np.column_stack((pts[:,:2]@rotation.T+origin,np.full(len(pts),z)))

def solve_pose(points,pixels,K,dist,limit=1.5):
    points=np.asarray(points,dtype=np.float64).reshape(-1,3)
    pixels=np.asarray(pixels,dtype=np.float64).reshape(-1,2)
    if len(points)<12 or len(points)!=len(pixels) or not np.isfinite(points).all() or not np.isfinite(pixels).all():
        raise ValueError("Need at least 12 valid ChArUco corners")
    ok,rvec,tvec=cv2.solvePnP(points,pixels,K,dist,flags=cv2.SOLVEPNP_ITERATIVE)
    if not ok: raise ValueError("Camera pose solve failed")
    R,_=cv2.Rodrigues(rvec)
    t=tvec.reshape(3)
    projection,_=cv2.projectPoints(points,rvec,tvec,K,dist)
    error=float(np.sqrt(np.mean(np.sum((projection.reshape(-1,2)-pixels)**2,axis=1))))
    center=-R.T@t
    if not np.isfinite(error) or error>limit or center[2]<=points[0,2] or np.any((points@R.T+t)[:,2]<=0):
        raise ValueError(f"Invalid overhead pose or high reprojection error: {error:.2f} px")
    return R,t,error

def auto_map(frame,K,dist,c):
    if c.get("board_origin_mm") is None or c.get("board_yaw_deg") is None:
        raise ValueError("Set measured board_origin_mm and board_yaw_deg using setup_camera.py")
    dictionary=cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
    board=cv2.aruco.CharucoBoard((7,5),.035,.025,dictionary)
    corners,ids,_,_=cv2.aruco.CharucoDetector(board).detectBoard(cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY))
    if ids is None or len(ids)<12:
        raise ValueError("Board not visible: need at least 12 ChArUco corners")
    pts=world_points(board.getChessboardCorners()[ids.ravel()],c["board_origin_mm"],c["board_yaw_deg"],c["plate"]["z"])
    if np.linalg.matrix_rank(pts[:,:2]-pts[:,:2].mean(axis=0))<2:
        raise ValueError("Board corners must span two dimensions")
    R,t,error=solve_pose(pts,corners,K,dist)
    return R,t,error,len(ids)

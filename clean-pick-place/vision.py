"""Local YOLO and calibrated camera ray intersection."""
from pathlib import Path
import numpy as np

def pixel_to_world(u,v,height,K,dist,R,t):
    import cv2
    K=np.asarray(K,dtype=float).reshape(3,3)
    R=np.asarray(R,dtype=float).reshape(3,3)
    t=np.asarray(t,dtype=float).reshape(3)
    if not np.allclose(R.T@R,np.eye(3),atol=1e-4) or not np.isclose(np.linalg.det(R),1,atol=1e-4):
        raise ValueError("Invalid camera rotation")
    p=cv2.undistortPoints(np.array([[[u,v]]],dtype=float),K,np.asarray(dist,dtype=float)).reshape(2)
    origin=-R.T@t
    ray=R.T@np.array([p[0],p[1],1.])
    if abs(ray[2])<1e-9:
        raise ValueError("Ray parallel to target plane")
    d=(height-origin[2])/ray[2]
    if d<=0:
        raise ValueError("Plane behind camera")
    xyz=origin+d*ray
    if not np.isfinite(xyz).all():
        raise ValueError("Invalid projected point")
    return xyz.tolist()

class Vision:
    def __init__(self, config):
        self.c=config
        required=("model_path","camera_matrix","distortion","world_to_camera_R","world_to_camera_t")
        if any(config.get(k) is None for k in required):
            raise ValueError("Missing measured camera calibration or local YOLO weights")
        p=Path(config["model_path"])
        if not p.is_file() or p.suffix != ".pt":
            raise ValueError("Local YOLO .pt weights required")
        from ultralytics import YOLO
        self.model=YOLO(str(p))

    def scan(self):
        import cv2
        cap=cv2.VideoCapture(self.c["camera_index"])
        try:
            ok,frame=cap.read()
            if not ok: raise ValueError("Camera unavailable")
        finally:
            cap.release()
        result=self.model.predict(frame,conf=self.c["confidence"],verbose=False,device="cpu")[0]
        objects=[]
        p=self.c["plate"]
        for box in result.boxes:
            label=result.names[int(box.cls.item())]
            h=self.c["object_center_heights"].get(label)
            if h is None or not (0<h<.2): continue
            x1,y1,x2,y2=box.xyxy[0].tolist()
            xyz=pixel_to_world((x1+x2)/2,(y1+y2)/2,p["z"]+h,self.c["camera_matrix"],
                  self.c["distortion"],self.c["world_to_camera_R"],self.c["world_to_camera_t"])
            if p["xmin"]<=xyz[0]<=p["xmax"] and p["ymin"]<=xyz[1]<=p["ymax"]:
                objects.append({"id":str(len(objects)), "label":label, "xyz":xyz,
                                "confidence":float(box.conf.item())})
        return objects

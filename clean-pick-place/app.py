from pathlib import Path
import json
from threading import Lock
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel
from kinematics import ik, fk, plan

ROOT=Path(__file__).resolve().parent
config=json.loads((ROOT/("config.json" if (ROOT/"config.json").exists() else "config.example.json")).read_text())
if config["mode"] not in ("demo","camera"):
    raise ValueError("Unknown mode")
app=FastAPI()
app.mount("/three",StaticFiles(directory=ROOT/"node_modules"/"three"),name="three")
lock=Lock()
objects=[{"id":"demo","label":"Simulated block","xyz":[.22,0.,.025],"confidence":1.}] if config["mode"]=="demo" else []
vision=None
generation=0

@app.get("/")
def index():
    return FileResponse(ROOT/"index.html")

@app.get("/state")
def state():
    with lock:
        return {"mode":config["mode"],"hardware_enabled":False,"plate":config["plate"],
                "objects":objects,"generation":generation,"points":fk([0.,.8,-1.2,.3])}

@app.post("/scan")
def scan():
    global vision,objects,generation
    with lock:
        if config["mode"]=="camera":
            objects=[]
            generation+=1
            try:
                from vision import Vision
                if vision is None: vision=Vision(config)
                objects=vision.scan()
            except Exception as e:
                raise HTTPException(400,str(e))
        return {"objects":objects,"generation":generation}

class Target(BaseModel):
    object_id: str
    generation: int
    x: float
    y: float

@app.post("/preview")
def preview(t:Target):
    with lock:
        obj=next((o for o in objects if o["id"]==t.object_id),None)
        if obj is None or t.generation!=generation:
            raise HTTPException(409,"Scan or selection expired")
        try:
            frames=plan(obj["xyz"],[t.x,t.y,obj["xyz"][2]],config["plate"])
        except ValueError as e:
            raise HTTPException(400,str(e))
        return {"frames":frames,"hardware_enabled":False}

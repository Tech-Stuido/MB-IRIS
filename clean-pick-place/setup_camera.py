"""Record measured board placement and check automatic pose; no motors."""
import json
from pathlib import Path
from mapping import capture,auto_map

ROOT=Path(__file__).resolve().parent
path=ROOT/"config.json"
c=json.loads((path if path.exists() else ROOT/"config.example.json").read_text())
print("Use the existing 7x5 ChArUco board, 35 mm squares, 25 mm markers, printed at actual size.")
print("Keep it flat, with its printed top-left OUTER corner measured relative to the robot base center.")
print("Align board columns toward robot +X, rows toward +Y for yaw=0. Check the printed orientation.")
try:
    f=input("Existing camera_calibration.json path: ").strip()
    c["intrinsics_file"]=str(Path(f).expanduser().resolve())
    origin=[float(x) for x in input("Board outer origin X Y in mm: ").split()]
    if len(origin)!=2: raise ValueError("Enter two measured coordinates")
    c["board_origin_mm"]=origin
    c["board_yaw_deg"]=float(input("Board columns angle from robot +X toward +Y (degrees): "))
    frame,K,dist=capture(c)
    R,t,error,n=auto_map(frame,K,dist,c)
    print(f"AUTO MAP OK: {n} corners, {error:.2f} px reprojection RMS")
    print("Camera center in robot mm:",(-R.T@t*1000).round(1))
    c["world_to_camera_R"]=R.tolist()
    c["world_to_camera_t"]=t.tolist()
    path.write_text(json.dumps(c,indent=2)+"\n")
    print("Saved config.json. Independently verify known physical points before enabling any motion.")
except (ValueError,OSError,KeyError,RuntimeError) as e:
    raise SystemExit(f"Mapping failed: {e}")

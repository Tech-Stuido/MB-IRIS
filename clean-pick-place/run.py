"""Minimal local terminal interface. No actuator output."""
import argparse
import json
from pathlib import Path
from kinematics import plan

ROOT = Path(__file__).resolve().parent

def main():
    parser = argparse.ArgumentParser(description="MB-IRIS pick-and-place preview")
    parser.add_argument("--demo", action="store_true", help="Use an explicitly simulated object")
    parser.add_argument("--map", action="store_true", help="Test automatic camera mapping without YOLO weights")
    args = parser.parse_args()
    config_path = ROOT / ("config.example.json" if args.demo else "config.json")
    if not config_path.is_file():
        parser.error("Measured camera config.json is required for real detection; see README.")
    try:
        config = json.loads(config_path.read_text())
        if args.map:
            from mapping import capture,auto_map
            frame,K,dist=capture(config)
            R,t,error,n=auto_map(frame,K,dist,config)
            print(f"AUTO MAP OK: {n} corners | {error:.2f} px RMS | motors disabled")
            return 0
        if args.demo:
            objects = [{"label": "Simulated block", "xyz": [.22, 0., .025], "confidence": 1.}]
        else:
            from vision import Vision
            objects = Vision(config).scan()
        print("DEMO" if args.demo else "CAMERA", "| PREVIEW ONLY | MOTORS DISABLED")
        if not objects:
            print("No supported detections inside the calibrated plate.")
            return 0
        for i, obj in enumerate(objects, 1):
            xyz = ", ".join(f"{v*1000:.1f}" for v in obj["xyz"])
            print(f"{i}: {obj['label']} | XYZ mm: {xyz} | confidence: {obj['confidence']:.2f}")
        choice = int(input("Select object number: "))
        if not 1 <= choice <= len(objects):
            raise ValueError("Invalid object number")
        src = objects[choice-1]["xyz"]
        x, y = (float(v)/1000 for v in input("Destination X Y (mm, space separated): ").split())
        frames = plan(src, [x, y, src[2]], config["plate"])
        print(f"Nominal trajectory: {len(frames)} frames. No physical movement.")
        for frame in frames:
            if frame["gripper"] != "hold":
                p = ", ".join(f"{v*1000:.1f}" for v in frame["points"][-1])
                print(f"  {frame['gripper']:6s} | tool XYZ mm: {p}")
        return 0
    except (ValueError, KeyError, OSError, RuntimeError) as exc:
        print(f"Preview rejected: {exc}")
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled. Motors disabled.")
        return 1

if __name__ == "__main__":
    raise SystemExit(main())

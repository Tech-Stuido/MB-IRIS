#!/usr/bin/env python3
"""Record measured assembled joint calibration. Does not energize any servo."""
import json
import os
from pathlib import Path

DEST = Path.home()/".config"/"mb-iris"/"arm_calibration.json"
TEMPLATE = Path(__file__).with_name("servo_calibration.json")

def build_profile(measurements):
    profile=json.loads(TEMPLATE.read_text())
    if set(measurements)!={str(ch) for ch in range(7)}:
        raise ValueError("All seven channels required.")
    for ch,m in measurements.items():
        lo,hi,p0,p1=m
        if not all(type(x) is int for x in m):
            raise ValueError("Integer measured endpoints required.")
        if not 0<=lo<hi<=90 or not 1000<=p0<=2000 or not 1000<=p1<=2000 or p0==p1:
            raise ValueError("Invalid endpoints for CH"+ch)
        profile["channels"][ch].update(angle_min=lo,angle_max=hi,
            pulse_min_us=min(p0,p1),pulse_max_us=max(p0,p1),
            pulse_direction="increasing" if p1>p0 else "decreasing",
            enabled=True,calibration_verified=True)
    a,b=measurements["4"],measurements["5"]
    if a[:2]!=b[:2] or a[2]>=a[3] or b[2]<=b[3] or a[2]+b[2]!=3500 or a[3]+b[3]!=3500:
        raise ValueError("Shoulder endpoints must be complementary, with identical logical limits.")
    # Preserve the established nominal shoulder mapping, including restricted subranges.
    for angle,pulse in zip(a[:2],a[2:]):
        if abs(pulse-(1500+500*angle/90))>2.5:
            raise ValueError("Shoulder endpoints do not match established nominal mapping.")
    return profile

def main():
    print("Stop the Pi controller, cut servo power and support the arm first.")
    print("Enter only previously measured and mechanically verified assembled endpoints.")
    print("Logical angles are 0–90. Pulse values must correspond to those logical angles.")
    print("Unloaded bench endpoints do NOT establish assembled limits.")
    measurements={}
    names=["Gripper","Wrist rotation","Wrist pitch","Elbow","Shoulder A","Shoulder B","Base"]
    for ch,name in enumerate(names):
        raw=input(f"CH{ch} {name}: logical_min logical_max pulse_at_min pulse_at_max: ")
        measurements[str(ch)]=tuple(map(int,raw.split()))
        if len(measurements[str(ch)])!=4:raise ValueError("Four values required.")
    profile=build_profile(measurements)
    print(json.dumps(profile,indent=2))
    if input("Type VERIFIED only if all assembled endpoints, shoulder alignment and clearance were physically checked: ")!="VERIFIED":
        print("Cancelled; no changes.")
        return
    DEST.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    if DEST.exists():
        if input("Replace existing local profile? Type REPLACE: ")!="REPLACE":return
    tmp=DEST.with_suffix(".tmp")
    fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    try:
        with os.fdopen(fd,"w") as f:
            json.dump(profile,f,indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp,DEST)
    finally:
        if tmp.exists():tmp.unlink()
    print("Saved "+str(DEST)+". No hardware commands were sent.")

if __name__=="__main__":
    try:main()
    except (ValueError,EOFError,KeyboardInterrupt,OSError) as exc:
        raise SystemExit("Not saved: "+str(exc))

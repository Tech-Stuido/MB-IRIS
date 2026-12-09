"""Nominal arm kinematics in meters/radians; simulation only."""
from math import atan2, acos, sin, cos, hypot, pi, isfinite

HEIGHT = .110
A = hypot(.205, .055)
OFFSET = atan2(-.055, .205)
B = .138
TOOL = .157
LIMITS = [(-pi/2, pi/2), (-.5236, 2.618), (-2.2689, 2.2689), (-1.3963, 1.5708)]

def fk(q):
    yaw, shoulder, elbow, wrist = q
    r = 0.
    z = HEIGHT
    pts = [[0., 0., 0.], [0., 0., z]]
    for length, angle in ((A, shoulder + OFFSET), (B, shoulder + elbow),
                          (TOOL, shoulder + elbow + wrist)):
        r += length * cos(angle)
        z += length * sin(angle)
        pts.append([r*cos(yaw), r*sin(yaw), z])
    return pts

def ik(x, y, z, pitch=-pi/2):
    if not all(isfinite(v) for v in (x,y,z,pitch)):
        raise ValueError("Non-finite target")
    yaw = atan2(y,x)
    r = hypot(x,y) - TOOL*cos(pitch)
    h = z - HEIGHT - TOOL*sin(pitch)
    d = (r*r+h*h-A*A-B*B)/(2*A*B)
    if abs(d) > 1:
        raise ValueError("Target outside nominal reach")
    solutions = []
    for beta in (acos(d), -acos(d)):
        alpha = atan2(h,r) - atan2(B*sin(beta), A+B*cos(beta))
        shoulder = alpha-OFFSET
        elbow = beta+OFFSET
        q = [yaw, shoulder, elbow, pitch-shoulder-elbow]
        if all(lo <= v <= hi for v,(lo,hi) in zip(q,LIMITS)):
            solutions.append(q)
    if not solutions:
        raise ValueError("Target violates nominal joint limits")
    return solutions

def plan(source, dest, plate):
    """Sample a Cartesian approach/lift/transfer/place path; no actuator output."""
    sx,sy,sz = source
    dx,dy,dz = dest
    if not all(isfinite(v) for v in (*source,*dest)):
        raise ValueError("Invalid coordinates")
    for x,y,z in (source,dest):
        if not (plate["xmin"]<=x<=plate["xmax"] and plate["ymin"]<=y<=plate["ymax"] and z>plate["z"]):
            raise ValueError("Target outside plate or below surface")
    safe_z = max(sz,dz)+.06
    waypoints = [([sx,sy,safe_z],"open"), (list(source),"close"),
                 ([sx,sy,safe_z],"closed"), ([dx,dy,safe_z],"closed"),
                 (list(dest),"open"), ([dx,dy,safe_z],"open")]
    frames=[]
    previous = None
    previous_xyz = None
    for target,action in waypoints:
        start = previous_xyz if previous_xyz is not None else target
        for i in range(1,21):
            xyz = [a+(b-a)*i/20 for a,b in zip(start,target)]
            candidates = ik(*xyz)
            candidates = [q for q in candidates if all(p[2]>=plate["z"]-1e-6 for p in fk(q))]
            if not candidates:
                raise ValueError("Nominal arm crosses plate plane")
            q = min(candidates, key=lambda v: sum((a-b)**2 for a,b in zip(v,previous))) if previous else candidates[0]
            if previous and max(abs(a-b) for a,b in zip(q,previous))>.25:
                raise ValueError("IK branch discontinuity")
            frames.append({"q":q,"points":fk(q),"gripper":action if i==20 else "hold"})
            previous=q
        previous_xyz=target
    return frames

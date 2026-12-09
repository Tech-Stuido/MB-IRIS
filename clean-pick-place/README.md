# MB-IRIS — minimal YOLO pick-and-place

No 3D workspace, web server, Node.js, ROS 2, MoveIt, LLM, Gemini, or voice control. Use the Dell terminal for object selection and destination entry. The original repository remains unchanged for hardware geometry and calibration reference.

## Run
From this directory on Dell:
```sh
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s tests
python run.py --demo
```
The demo uses a simulated object. All commands are preview-only and never drive a motor. Enter destination X/Y in millimeters, in the robot base frame. Invalid or unreachable paths are rejected.

## Automatic camera mapping
Reuse the original 7x5 ChArUco board (35 mm squares, 25 mm markers, DICT_4X4_50) and measured camera_calibration.json. Keep the board rigid, flat and visible in the camera frame. If intrinsics are missing, run the original files/calibrate_camera.py from the old checkout once. Verify actual printed scale and board orientation. Measure the outer board origin relative to the robot base and its orientation once; do not guess.
```sh
python setup_camera.py
python run.py --map
```
The mapping uses the same camera resolution as calibration, detects at least 12 corners, solves the camera-to-robot transform and rejects poor reprojection or invalid overhead pose. It recalculates the pose on each YOLO scan. If the board is hidden, mapping fails rather than reusing stale coordinates. The board must stay fixed relative to the robot. Independently check known points across the plate; reprojection error alone does not establish physical accuracy.
Set measured plate bounds and object center heights in config.json and choose a local YOLO .pt weights path. Generic weights may not recognize arbitrary blocks. Run `python run.py` to scan once, select a detection and preview a trajectory. A monocular box center is only an approximate grasp location. No real motor output.

## Remaining hardware work
The nominal model uses files/iris_arm.urdf geometry: shoulder height 110 mm, shoulder-to-elbow (205,-55) mm, forearm 138 mm, straight tool length 157 mm. Actual tool center and joint ranges must be measured. Channels: 0 gripper, 1 wrist roll, 2 wrist pitch, 3 elbow, 4 and 5 paired shoulder, 6 base. The baseline repository has all seven channels unverified. This application deliberately has no motor output yet. Preview checks nominal limits and plate-plane clearance, not complete collisions or motor loads. Calibrate each servo and paired shoulder, validate power and physical reach, then connect the existing Pi controller using its verified calibration, authenticated commands, STOP, bounded speed, and staged physical testing. Never apply nominal IK angles directly to uncalibrated servos.

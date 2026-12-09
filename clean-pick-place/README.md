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

## Real camera
Copy config.example.json to config.json if not already present. Supply measured camera intrinsics, distortion, and world-to-camera rotation R and translation t in meters. Coordinates are in the robot base frame (Z up). Set measured plate bounds and object center heights, the camera index, and a local YOLO .pt weights path. Generic weights may not recognize arbitrary blocks. Run `python run.py` to scan once, select a supported detection by number, and preview a trajectory. Re-run to scan again. Never use guessed camera calibration; verify projected positions against measured reference points. A monocular box center is only an approximate grasp location.

## Remaining hardware work
The nominal model uses files/iris_arm.urdf geometry: shoulder height 110 mm, shoulder-to-elbow (205,-55) mm, forearm 138 mm, straight tool length 157 mm. Actual tool center and joint ranges must be measured. Channels: 0 gripper, 1 wrist roll, 2 wrist pitch, 3 elbow, 4 and 5 paired shoulder, 6 base. The baseline repository has all seven channels unverified. This application deliberately has no motor output yet. Preview checks nominal limits and plate-plane clearance, not complete collisions or motor loads. Calibrate each servo and paired shoulder, validate power and physical reach, then connect the existing Pi controller using its verified calibration, authenticated commands, STOP, bounded speed, and staged physical testing. Never apply nominal IK angles directly to uncalibrated servos.

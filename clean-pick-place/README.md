# MB-IRIS clean pick-and-place
This is an independent application under clean-pick-place/. The old project is unchanged. Only YOLO, calibrated vision, deterministic kinematics and a local 3D workspace belong here. No ROS, LLMs, voice, cloud APIs, or agents.

## Run on Dell
Use Python 3.11–3.13 and Node/npm. From this directory:
```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
npm install
python -m unittest discover -s tests
python -m uvicorn app:app --host 127.0.0.1 --port 8780
```
Open http://127.0.0.1:8780. Demo mode is explicitly simulated. Select the blue object, then click the plate to set a destination, then Preview. Drag to orbit; scroll to zoom. No camera images are shown in this interface.

## Real camera
Copy config.example.json to config.json. Supply measured camera intrinsics, distortion coefficients, and the world-to-camera rotation matrix R and translation t in meters. Coordinates are in the robot base frame (Z up; plate at z=0 for the initial geometry). Measure plate boundaries in that frame. Choose a supported YOLO .pt weights file already on disk and set model_path. Define measured object center heights (meters); detections with unknown height are not accepted as pick targets. The model must recognize your chosen objects; generic COCO weights do not detect arbitrary blocks. Change mode to camera, restart, and click Scan. The camera mount and calibration must remain fixed. Validate mapped coordinates against several physically measured reference points before attempting any motion. A monocular bounding-box center is only an approximate grasp point, especially for irregular objects.

## Geometry and hardware
The simulation uses the existing files/iris_arm.urdf nominal geometry: shoulder height 110 mm, shoulder-to-elbow (205, -55) mm, forearm 138 mm, nominal straight tool length 157 mm. This assumes wrist roll and gripper articulation do not change the tool-center position; measure the actual TCP and adjust before hardware acceptance. The joint limits are nominal URDF limits, NOT verified physical servo limits.
Channels: 0 gripper, 1 wrist roll, 2 wrist pitch, 3 elbow, 4 and 5 paired shoulder, 6 base. Existing Pi calibration marks every channel unverified. This first increment has NO motor output or network connection to the Pi. The trajectory preview only checks nominal joint range, workspace bounds and plane clearance, not full collision geometry or motor loads. Never apply its angles directly to the servos. Next hardware step: calibrate each joint and the paired shoulder, measure safe limits and TCP, then qualify an authenticated Pi controller with STOP and staged low-speed movement. No automatic motion on detection. No real movement until a complete plan is validated. Keep existing source, calibration, and hardware safety controls intact.

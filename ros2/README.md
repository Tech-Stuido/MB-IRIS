# MB-IRIS ROS 2 digital model
Build on Dell with ROS 2 Lyrical sourced:
```sh
cd ~/MB-IRIS
colcon --log-base /tmp/iris-ros-log build --base-paths ros2 --build-base /tmp/iris-ros-build --install-base ~/iris_ros2_ws/install --packages-select iris_description
source ~/iris_ros2_ws/install/setup.bash
ros2 launch iris_description display.launch.py
```
This visualization uses the existing IRIS URDF. It does not connect to the Pi or drive motors. The dimensions, axes and joint limits are provisional. Existing gripper visualization is a simplified rotating link, not a modeled jaw mechanism. Physical mapping, collision geometry, MoveIt configuration and marker pose estimation are future integration steps.

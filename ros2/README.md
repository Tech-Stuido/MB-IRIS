# MB-IRIS digital model
On Dell:
```sh
cd ~/MB-IRIS
source /opt/ros/lyrical/setup.bash
colcon build --base-paths ros2 --packages-select iris_description
source install/setup.bash
ros2 launch iris_description display.launch.py
```
The refined model is installed from iris_description/urdf. It uses aligned primitive geometry, collision geometry, a two-finger mimic gripper and isolated ROS topics under /iris_model. Close older launch sessions before starting. No physical controller is connected. Dimensions, axes, gripper linkage and joint limits are provisional visualization assumptions, not measured physical geometry or verified operating limits. MoveIt integration remains pending.

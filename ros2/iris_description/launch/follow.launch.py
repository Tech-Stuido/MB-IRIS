from pathlib import Path
from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node

def generate_launch_description():
    share=Path(get_package_share_directory("iris_description"))
    model=(share/"urdf"/"iris_arm.urdf").read_text()
    remaps=[("/tf","/iris_model/tf"),("/tf_static","/iris_model/tf_static"),
            ("/joint_states","/iris_model/joint_states"),
            ("/robot_description","/iris_model/robot_description")]
    return LaunchDescription([
        DeclareLaunchArgument("camera",default_value="0"),
        DeclareLaunchArgument("mode",default_value="color"),
        DeclareLaunchArgument("color",default_value="red"),
        Node(package="robot_state_publisher",executable="robot_state_publisher",
             namespace="iris_model",parameters=[{"robot_description":model,"publish_frequency":30.0}],
             remappings=remaps,output="screen"),
        Node(additional_env={"LIBGL_ALWAYS_SOFTWARE": "1", "GALLIUM_DRIVER": "llvmpipe",
                              "QT_QPA_PLATFORM": "xcb", "QT_XCB_GL_INTEGRATION": "xcb_glx"},
             package="rviz2",executable="rviz2",namespace="iris_model",
             remappings=remaps,arguments=["-d",str(share/"rviz"/"iris.rviz")],output="screen"),
        Node(additional_env={"OPENCV_OPENCL_RUNTIME": "disabled", "QT_QPA_PLATFORM": "xcb"},
             package="iris_description",executable="marker_follow.py",
             arguments=["--camera",LaunchConfiguration("camera"),
                        "--mode",LaunchConfiguration("mode"),"--color",LaunchConfiguration("color")],output="screen"),
    ])

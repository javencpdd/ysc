from setuptools import setup

setup(
    name="lite3_ros2",
    version="2.0.0",
    packages=["lite3_ros2"],
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/lite3_ros2"]),
        ("share/lite3_ros2", ["package.xml"]),
    ],
    maintainer="Lite3 Monitor",
    maintainer_email="maintainer@localhost.local",
    description="Lite3 telemetry services for ROS2",
    license="Proprietary",
    entry_points={
        "console_scripts": ["bridge = lite3_ros2.bridge:main", "publisher = lite3_ros2.publisher:main"]
    },
)

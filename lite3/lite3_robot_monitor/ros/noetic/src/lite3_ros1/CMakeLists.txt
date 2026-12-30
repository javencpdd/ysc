cmake_minimum_required(VERSION 3.5)
project(lite3_ros1)
find_package(catkin REQUIRED)
catkin_package()
catkin_install_python(PROGRAMS scripts/bridge.py scripts/publisher.py
    DESTINATION ${CATKIN_PACKAGE_BIN_DESTINATION})

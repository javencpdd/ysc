**欢迎查看云深处科技的绝影Lite3开发指南！**

**Welcome to the DeepRobotics Jueying Lite3 Development Guide! Please click to switch to English ****.**

****

**指南/Guide**

---

[卡片] 运动开发指南04-21 11:43 更新

该指南介绍了绝影Lite3运动主机的开发方法，包含如下内容：

1. ●绝影Lite3机器人的**运动系统架构**，包括身体、关节、足底及IMU坐标系定义与规格参数；

1. ●基于Lite3运动控制SDK进行算法二次开发的完整流程、程序架构与关键步骤。

开发者可据此在Lite3上实现机器人的运动控制开发。

---

[卡片] 感知开发指南04-21 16:36 更新

该指南介绍了绝影Lite3感知主机的开发方法，包含如下内容：

1. ●完整开发环境准备及配置流程，包括**远程登录**、**ROS版本查看与切换**、**深度相机**驱动与测试方法。

1. ●三大核心功能软件包：

  1. ○**运动通信功能包**，实现机器人**ROS与UDP协议转换**；

  1. ○**识别跟随功能包**，基于**YOLOv8和DeepStream**实现**人体识别与自动跟随**；

  1. ○基于**激光雷达的建图、定位、导航与避障功能包**，提供从**SLAM建图**到**自主导航**的全套解决方案。

开发者可直接依照该指南完成上位机与机器人的感知数据交互与功能开发。

---

[卡片] 运动主机通讯接口04-21 11:42 更新

该指南介绍了绝影Lite3运动主机的底层通信协议指南，包含如下内容：

1. ●基于**UDP协议与运动主机**进行数据交互的通信机制，包括简单指令与复杂指令的协议结构、指令集定义和数据包格式；

1. ●涵盖**心跳、状态转换、运动控制、模式切换、数据保存**及**感知设置**等功能的全部控制指令集。

---

[卡片] Lite3探索版教育科研套件安装说明书08-06 14:41 更新

该指南介绍了绝影Lite3探索版教育科研套件的硬件装配及软件算法部署全流程，包含如下内容：

1. ●选配套件的**硬件构成与安装规范**，包括零件清单明细、激光雷达与相机模块的安装、算力模组装配，以及线束连接步骤。

1. ●软件**算法环境部署与SLAM算法复现**，包括远程连接与编译环境搭建、激光雷达与深度相机驱动安装、FAST‑LIVO2算法编译与配置，以及离线数据集测试和机器狗实机运行验证。

---

[卡片] Lite3探索版运动主机SDK模式08-05 13:18 更新

该指南介绍了绝影Lite3运动主机SDK模式，包含如下内容：

1. ●SDK模式开启前的**环境准备与通信配置**，包括SSH远程连接运动主机、SDK Service功能包的安装与编译部署等前置操作。

1. ●SDK模式的**操作流程与运动控制**，包括模式的开启与关闭、SDK Deploy功能包的运行部署，以及通过摇杆执行站立、RL控制、旋转、趴下等运动指令。

---

**代码与模型资源：**

**URDF模型**

[卡片] GitHub - DeepRoboticsLab/deep_robotics_model: URDFhttps://github.com/DeepRoboticsLab/deep_robotics_model

[卡片] AtomGit | GitCode - 全球开发者的开源社区,开源代码托管平台https://gitcode.com/DEEPRoboticsLab/URDF_model

**rl_training 代码**

[卡片] GitHub - DeepRoboticsLab/rl_training: RL_Training https://github.com/DeepRoboticsLab/rl_training

[卡片] AtomGit | GitCode - 全球开发者的开源社区,开源代码托管平台https://gitcode.com/DEEPRoboticsLab/rl_training

**Lite3_rl_deploy 代码**

[卡片] GitHubhttps://github.com/DeepRoboticsLab/Lite3_rl_deploy

[卡片] AtomGit | GitCode - 全球开发者的开源社区,开源代码托管平台https://gitcode.com/DEEPRoboticsLab/Lite3_rl_deploy

**二次开发教学视频：**

**Bilibili：【四足运控，从入门到精通】**

[卡片] 云深处实验室的个人空间-云深处实验室个人主页-哔哩哔哩视频https://space.bilibili.com/3546975261690117/lists/6779152

**YouTube：****Quadruped Robot Control**

[卡片] youtubehttps://www.youtube.com/watch?v=6kzpja9FneA&list=PLQQnSiJ-BD-QoqBOgiSpgSKm2WTnlgfwB

---
**更新日期（仅中文版包含）：******

**文档版本：V1.0.0**

**文档软件需求：**

1. ●**V2.4.23**或更高版本的**robot_server**；

1. ●**V3.8.3**或更高版本的**整机软件包**。

如需查看robot_server版本，可进入导航主机（默认地址为**192.168.1.106**）运行命令：

```
dpkg -l robot_server
```

---

# **1 准备**

## **1.1 SSH连接**

所有配置必须在运动主机上完成，首先需通过 SSH 连接到运动主机。

**【注意】** 在SSH连接之前，确保电脑和手柄都必须连接到WiFi，名称：``lite3********，密码：``12345678（如果密码错误，请联系技术支持）

```
# ssh <username>@<motion_host_IP>
ssh XXXXXX@192.168.X.XXX

# 默认运动主机用户名和运动主机地址：ysc@192.168.2.1
# 默认密码：' (英文单引号)
# 输入密码，将远程连接到Lite3运动主机
```

## **1.2 外部网络连接**

```
# 检测可用的wifi并进行连接
sudo nmcli dev wifi list
sudo nmcli dev wifi connect "name" password "password" ifname wlan0
```

连接之后，可以使用``ping 命令检测是否能连接外部网络。

若成功，请进入”1.3 SDK Service功能包“安装步骤；

若失败，请在终端中输入以下命令以打开配置文件：

```
cd ~/etc/netplan
vim config.yaml
```

删除网关配置：

```
# 以下是一个示例；请根据实际情况进行删除。
network:
version: 2
renderer: NetworkManager
ethernets:
eth1:
addresser:
- 192.168.1.120/24
- 192.168.137.120/24
gateway4: 192.168.137.120   # 删除这个gateway.
nameservers:
addresser: [223.5.5.5]
```

保存后应用更改：

```
sudo netplan apply
```

应用后，再次使用``ping 命令检测是否能连接外部网络。

## **1.3 **SDK Service功能包安装

SDK Service功能包是Lite3 SDK部署的配套服务程序，它将 UDP 消息转换为 SDK 使用的 ROS2 消息并进行传输，用户可根据需要进行开机自启动配置。

SDK Service功能包提供镜像和手动两种安装方案：

1. ●镜像安装：请先确认您的 Lite3 系统镜像版本已安装 SDK Service功能包。如已安装，请进入“2. SDK 模式开启”部分；如镜像尚未升级或未安装相应功能包，请联系**售后**。

1. ●手动安装：请按照以下步骤进行安装。

### **1.3.1 **ROS2安装

当前Lite3 运动主机系统使用 Ubuntu 20.04，请安装 ROS2 Foxy，除非您的环境已采用不同的标准化配置。

请按照官网步骤进行安装：

ROS2 foxy: [https://docs.ros.org/en/foxy/Installation.html](https://docs.ros.org/en/foxy/Installation.html)

![](/core/api/resources/img/5eecdaf48460cde5084b829441ffdeeeb0a87b59ba5e111075b8339e1c4c24830dd9a450996693588d68742cd653602a8169d9d9ddf3b83f35edf11d003c1ffc22958b675ee0369fe60b418adfa7f7848eefe4652416644a1d9b5e82b49c841a?x-oss-process=image/resize,w_1500,m_lfit,limit_1/ignore-error,1&docKey=QvjnA3J9rvQVyOXo)

![](/core/api/resources/img/5eecdaf48460cde5084b829441ffdeeeb0a87b59ba5e111075b8339e1c4c24830dd9a450996693588d68742cd653602aa3ba6b64951bcf7e1134586b5a3cdecee1327f805fcb8d08ea796a1a55e1261617ac6fa5bc89c493b241f38a206535c7?x-oss-process=image/resize,w_1500,m_lfit,limit_1/ignore-error,1&docKey=QvjnA3J9rvQVyOXo)

### **1.3.2 **``**network.toml****配置**

SSH登录运动主机后，在终端中输入以下命令以打开网络配置文件：

```
vim ~/jy_exe/conf/network.toml
```

将配置文件``network.toml修改为以下内容：

```
ip = '192.168.2.1'
target_port = 43897
local_port = 43893

ips = ['192.168.1.103']
ports = [43897]
```

保存修改后退出。

```
:wq
```

### **1.3.3 **Service安装

1. 1.使用 git clone 下载或使用 scp 传输软件包

```
# cd <项目存储路径>
cd xxxxxxxxxx

# 方法1. 使用git clone下载
git clone https://github.com/DeepRoboticsLab/sdk_deploy.git

# 方法2. 使用 scp 将文件传输到 Lite3，密码是 '（单引号）
ssh ysc@192.168.2.1 "mkdir -p ~/sdk_service/src"
scp -r ~/sdk_deploy/src/drdds ~/sdk_deploy/src/lite3_transfer ~/sdk_deploy/src/lite3_sdk_service ysc@192.168.2.1:~/sdk_service/src
```

1. 2.安装

  1. a.一键配置：运行``lite3_sdk_service/src/lite3_sdk_service的``setup_service.sh一键部署脚本，自动完成ROS2功能包编译与开机自启动配置。若一键配置失败，进入b. 手动编译软件包。

```
cd ~/sdk_service/src/lite3_sdk_service
chmod +x setup_service.sh
./setup_service.sh
```

  1. b.手动编译软件包（若一键配置失败，可选择手动编译）

```
cd ~/sdk_service
source /opt/ros/foxy/setup.bash
colcon build --packages-up-to lite3_sdk_service
```

1. 3.运行查看软件包是否成功安装：

```
source install/setup.bash
ros2 run lite3_sdk_service sdk_service
```

安装成功信息：

![](/core/api/resources/img/5eecdaf48460cde5084b829441ffdeeeb0a87b59ba5e111075b8339e1c4c24830dd9a450996693588d68742cd653602a27905087190dd0b9a7ec4020ce206e4cf21d4e0547c94cdb80cc264b12e71356132616eeaceaeb9c4e522baf2b4001f7?x-oss-process=image/resize,w_1500,m_lfit,limit_1/ignore-error,1&docKey=QvjnA3J9rvQVyOXo)

1. 4.（可选）若需要开机自启动配置，请查看

[sdk_deploy/src/lite3_sdk_service/README.md at e3440a925e96fc7c65efd589ffdb31e5eb3bd180 · DeepRoboticsLab/sdk_deploy](https://github.com/DeepRoboticsLab/sdk_deploy/blob/e3440a925e96fc7c65efd589ffdb31e5eb3bd180/src/lite3_sdk_service/README.md)的Auto-start on Boot (Systemd)部分

---

# **2 SDK模式开启**

当前默认控制器模式设置为手柄模式，如果您想切换为键盘控制，请在 ``main.cpp 中将``RemoteCommandType::kRetroidGamepad 修改为``RemoteCommandType::kKeyBoard。

请使用云深处科技APP进行之后的操作。

![](/core/api/resources/img/5eecdaf48460cde5084b829441ffdeeeb0a87b59ba5e111075b8339e1c4c24830dd9a450996693588d68742cd653602afc228fb22ff2c4af52b1b609c6c0152abf63bfd9b4d48db114cd23c95f89ad17ef31a1b22bf39cb5f665a38ca575c6ae?x-oss-process=image/resize,w_1500,m_lfit,limit_1/ignore-error,1&docKey=QvjnA3J9rvQVyOXo)

## **2.1 手柄SDK模式开启**

**【注意】**请确保在安全状态（如空闲状态）下切换Lite3的SDK模式，否则可能导致机器损坏或人身伤害。

**【注意】**需要先开启手柄SDK模式，再启动SDK Deploy终端。

点击手柄设置中的``SDK模式右侧的滑块，当滑块变为蓝色时，表示已启用 SDK 模式。反之，SDK 模式将失效，系统将切换至 MPC 模式。

![](/core/api/resources/img/5eecdaf48460cde59fc6530317161cf4edc841997593ac5375b8339e1c4c24830dd9a450996693588d68742cd653602a7a5c135778ee098c43db4bf0a08039039d33b7f245341a0947a03f6c57d8008306220a8c62fab2b212c9ca267370c121?x-oss-process=image/resize,w_1500,m_lfit,limit_1/auto-orient,1/ignore-error,1&docKey=QvjnA3J9rvQVyOXo)

## **2.2 Lite3姿态调整**

SDK模式开启后，Lite3 将自动执行回零，并进入准备姿势，这期间需要一定处理时间，请等待约 10 秒。

![](/core/api/resources/img/5eecdaf48460cde5084b829441ffdeeeb0a87b59ba5e111075b8339e1c4c24830dd9a450996693588d68742cd653602a7a5c135778ee098ce8d4a5da9438ce505de9b6711c312489bddfa8bf7bbc0623664f6f2ac2b100bd6aa8faec5bdafe32?x-oss-process=image/resize,w_1500,m_lfit,limit_1/ignore-error,1&docKey=QvjnA3J9rvQVyOXo)![](/core/api/resources/img/5eecdaf48460cde5084b829441ffdeeeb0a87b59ba5e111075b8339e1c4c24830dd9a450996693588d68742cd653602a7a5c135778ee098ce8d4a5da9438ce505de9b6711c312489bddfa8bf7bbc0623664f6f2ac2b100bd6aa8faec5bdafe32?x-oss-process=image/resize,w_1500,m_lfit,limit_1/ignore-error,1&docKey=QvjnA3J9rvQVyOXo)

随后，请手动旋转各关节，确认其能够自由、无阻力地活动，且未处于阻尼模式。在此之后，方可执行站立或行走操作。否则，Lite3 可能出现突然跳起或冲刺等危险行为。

![](/core/api/resources/img/5eecdaf48460cde5084b829441ffdeeeb0a87b59ba5e111075b8339e1c4c24830dd9a450996693588d68742cd653602a27905087190dd0b90de2ca0fcd5d2c019ebacc06fa8355999a4eae98f536f0e024660e43719130801f74bde8ade926c7?x-oss-process=image/resize,w_1500,m_lfit,limit_1/ignore-error,1&docKey=QvjnA3J9rvQVyOXo)

## **2.3 **改变话题频率（可选）

可以在手柄上使用APP来调整 /JOINTS_DATA 和 /IMU_DATA 的发布频率。

![](/core/api/resources/img/5eecdaf48460cde5084b829441ffdeeeb0a87b59ba5e111075b8339e1c4c24830dd9a450996693588d68742cd653602a822951806323f896795afa1380f5e9b64a805f01e0470e3cffa902eac02e0e4250a9f0b59385de54738429ae9f2d2dc2?x-oss-process=image/resize,w_1500,m_lfit,limit_1/auto-orient,1/ignore-error,1&docKey=QvjnA3J9rvQVyOXo)

---

# **3 SDK部署**

确保已SSH登录运动主机（见1.1 SSH连接），之后进行如下操作。

## **3.1 **SDK Deploy功能包下载

```
# cd <项目存储路径>
cd xxxxxxxxxx

# 方法1. 使用git clone下载
git clone https://github.com/DeepRoboticsLab/sdk_deploy.git

# 方法2. 使用 scp 将文件传输到 Lite3，密码是 '（单引号）
ssh ysc@192.168.2.1 'mkdir -p ~/Lite3_sdk_deploy/src'
scp -r ~/sdk_deploy/src/drdds ~/sdk_deploy/src/Lite3_sdk_deploy ysc@192.168.2.1:~/Lite3_sdk_deploy/src
```

## **3.2 **SDK Deploy功能包编译

```
cd Lite3_sdk_deploy
source /opt/ros/foxy/setup.bash
colcon build --packages-up-to lite3_sdk_deploy --cmake-args -DBUILD_PLATFORM=arm
```

## **3.3 **SDK Deploy功能包运行

```
cd Lite3_sdk_deploy
source install/setup.bash
ros2 run lite3_sdk_deploy rl_deploy
```

---

# **4 运动控制**

Y：进入站立模式

A：进入RL控制模式

左摇杆：前进/向左/后退/向右

右摇杆：顺时针/逆时针旋转

同时按下左右摇杆：进入阻尼模式趴下，3秒后进入空闲模式

---

# **5 SDK模式关闭**

**【注意】**必须在机器狗趴下状态下进行操作。

![](/core/api/resources/img/5eecdaf48460cde5084b829441ffdeeeb0a87b59ba5e111075b8339e1c4c24830dd9a450996693588d68742cd653602a7a5c135778ee098ce8d4a5da9438ce505de9b6711c312489bddfa8bf7bbc0623664f6f2ac2b100bd6aa8faec5bdafe32?x-oss-process=image/resize,w_1500,m_lfit,limit_1/ignore-error,1&docKey=QvjnA3J9rvQVyOXo)

**【注意】**必须先关闭手柄SDK模式，再退出SDK deploy的终端。

1. 1.在手柄中设置里关闭SDK模式

![](/core/api/resources/img/5eecdaf48460cde5084b829441ffdeeeb0a87b59ba5e111075b8339e1c4c24830dd9a450996693588d68742cd653602a8169d9d9ddf3b83fead5b63d4db7f03ffa11e6328a3c99d8138d8aeb44e7ab40a762858c9e5c6ec515b67de9bdaaa46b?x-oss-process=image/resize,w_1500,m_lfit,limit_1/ignore-error,1&docKey=QvjnA3J9rvQVyOXo)

1. 2.关闭SDK模式后在SDK deploy终端消息打印页面按下Ctrl+C，退出SDK模式
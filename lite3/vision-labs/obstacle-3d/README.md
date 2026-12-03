# obstacle-3d — 点云 3D 障碍物聚类（浏览器可视化）

**作用**：订阅 Fast-LIO 的点云，剔掉地面后把剩下的点聚成 3D 框，在浏览器里显示；
还能"录一段背景"，之后用**洋红框标出相对背景新增的物体**（几何新颖性，不是语义识别）。

## 文件

| 文件 | 行数 | 作用 |
|---|---|---|
| `obstacle_backend_step1.py` | 524 | **主程序**：ROS2 订阅 + 地面平面分割 + 聚类 + 浏览器 UI + 背景体素基线 |
| `gpu_obstacle_backend.py` | 94 | **CUDA 加速壳**：用 ctypes 加载 `.so`，把 `cluster_boxes` 换成 GPU 版，其余逻辑不变 |
| `obstacle_clusters.cu` | 73 | CUDA 连通域聚类实现 |
| `libobstacle_clusters.so` | — | 上面 `.cu` 的 aarch64 编译产物（CUDA 11.4 / Xavier NX） |
| `README-onsite.txt` | — | 103 上的原始英文说明（现场笔记，保留原样） |

`gpu_obstacle_backend.py` 必须与 `obstacle_backend_step1.py`、`.so` **同目录**（用 `Path(__file__).with_name` 找 `.so`，
并 `import obstacle_backend_step1`）。

## ROS 接口

| 方向 | 话题 / 类型 | 说明 |
|---|---|---|
| 订阅 | `/cloud_registered`（`sensor_msgs/PointCloud2`，sensor QoS） | Fast-LIO 配准后的点云 |
| 发布 | `/research/ground_points` | 判为地面的点 |
| 发布 | `/research/obstacle_points` | 判为障碍的点 |
| 发布 | `/research/objects`（`std_msgs/String`） | 目标列表（JSON） |

## 用法（必须先 source ROS 2 Foxy）

```bash
source /opt/ros/foxy/setup.bash

# 纯 CPU 版
python3 obstacle_backend_step1.py --port 8003 --tolerance 0.04

# CUDA 版（先用 --benchmark 验证 GPU/CPU 结果一致 + 看耗时）
python3 gpu_obstacle_backend.py --benchmark
python3 gpu_obstacle_backend.py --port 8003
```

| 参数 | 默认 | 说明 |
|---|---|---|
| `--port` | `8003` | 浏览器 UI 端口 |
| `--tolerance` | `0.04` | 地面平面容差（米） |

界面内的可调项：地面选取 → 物体点高度区间（默认 0.08~2.0 m）/ 最小点数 12 / 最大 XY 跨度 2.5 m / XY ROI。

## 三条硬约束（代码注释里作者自己写的）

1. **不是自由空间认证**：`The plane band is NOT certified free space; do not wire this stage to navigation`
   —— 不要接到 Nav2 costmap 或任何"可通过"判定。
2. **不做语义识别**：`No neural object classification is performed`，它只知道"这里有一团点"，
   不知道是椅子还是人；洋红框表示"相对背景是新的"。
3. **LIO 重启就要重标定**：Faster-LIO 重启或其参考系重置后，平面与背景都要重新选/重新录。

## 局限

- 依赖 Fast-LIO 的点云；雷达没供电 / LIO 没起 → 页面无数据
- 背景模型假设**家具与机器人静止**，机器人一动就会误报
- 遮挡、稀疏观测、地图漂移都会造成漏检或框分裂/合并
- 仅感知验证用；无鉴权，内网

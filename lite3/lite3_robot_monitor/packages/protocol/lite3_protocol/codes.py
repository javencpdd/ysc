"""Read-only Lite3 telemetry identifiers and display labels."""

from typing import Dict, Final

MSG_ROBOT_STATE: Final[int] = 0x0901  # 机器人综合状态
MSG_JOINT_ANGLE: Final[int] = 0x0902  # 关节角度
MSG_JOINT_VELOCITY: Final[int] = 0x0903  # 关节角速度

HEADER_SIZE: Final[int] = 12  # 通用消息头长度
JOINT_COUNT: Final[int] = 12  # Lite3 关节数量

# 0x0901 各段长度（保持与原脚本一致）
ROBOT_STATE_PAYLOAD_SIZE: Final[int] = 208
JOINT_PAYLOAD_SIZE: Final[int] = 96

# 状态码映射表（与原脚本完全一致，不做任何删减）
BASIC_STATE_MAP: Final[Dict[int, str]] = {
    1: "趴下状态",
    4: "准备起立",
    5: "正在起立",
    6: "力控状态",
    7: "正在趴下",
    8: "失控保护",
    9: "姿态调整",
    11: "执行翻身",
    16: "AI状态",
    17: "回零状态",
    18: "执行后空翻",
    20: "执行打招呼",
    98: "未初始化(关节未回零)",
}

GAIT_STATE_MAP: Final[Dict[int, str]] = {
    0: "平地低速",
    2: "通用越障",
    4: "平地中速",
    5: "平地高速",
    6: "抓地越障",
    12: "太空步",
    13: "高踏步",
}

POLICY_STATE_MAP: Final[Dict[int, str]] = {
    0: "AI基础步态",
    16: "AI跳跃步态",
    18: "AI站立步态",
    20: "AI极速步态",
}

MOTION_STATE_MAP: Final[Dict[int, str]] = {
    0: "无动作",
    1: "踏步",
    2: "扭身体",
    4: "扭身跳",
    11: "向前跳",
}

JOINT_NAMES = tuple(
    f"{leg}_{joint}" for leg in ("LF", "RF", "LB", "RB") for joint in ("hip", "thigh", "calf")
)

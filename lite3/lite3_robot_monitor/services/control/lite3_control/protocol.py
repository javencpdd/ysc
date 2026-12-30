"""Approved Lite3 command catalogue. No raw-command entrypoint."""

import struct
from dataclasses import dataclass


@dataclass(frozen=True)
class Preset:
    name: str
    code: int
    value: int
    group: str
    note: str
    danger: bool


# Values follow the vendor's movement protocol, sections 1.2.2–1.2.13.
PRESETS = (
    Preset("起立/趴下", 0x21010202, 0, "状态", "在趴下状态与初始站立状态之间轮流切换", False),
    Preset("回零", 0x21010C05, 0, "状态", "初始化机器人关节，需先摆到准备姿势", False),
    Preset("进入AI", 0x21010528, 0, "状态", "", False),
    Preset("退出AI", 0x2101052B, 0, "状态", "", False),
    Preset("原地模式", 0x21010D05, 0, "模式", "AI 状态下无效", False),
    Preset("移动模式", 0x21010D06, 0, "模式", "AI 状态下无效", False),
    Preset("自主模式", 0x21010C03, 0, "模式", "★ 发送速度指令前必须先切到自主模式", False),
    Preset("手动模式", 0x21010C02, 0, "模式", "切回手柄控制", False),
    Preset("平地低速", 0x21010300, 0, "步态", "", False),
    Preset("平地中速", 0x21010307, 0, "步态", "", False),
    Preset("平地高速", 0x21010303, 0, "步态", "", False),
    Preset("正常/匍匐", 0x21010406, 0, "步态", "两个步态之间轮流切换", False),
    Preset("通用越障", 0x21010401, 0, "步态", "", False),
    Preset("抓地越障", 0x21010402, 0, "步态", "", False),
    Preset("高踏步越障", 0x21010407, 0, "步态", "", False),
    Preset("扭身体", 0x21010204, 0, "动作", "需处于力控状态（静止站立）", False),
    Preset("太空步", 0x2101030C, 0, "动作", "需处于力控状态", False),
    Preset("扭身跳", 0x2101020D, 0, "动作", "需处于力控状态", True),
    Preset("翻身", 0x21010205, 0, "动作", "需处于趴下状态", True),
    Preset("向前跳", 0x2101050B, 0, "动作", "需处于趴下状态，前方 2m 内无障碍", True),
    Preset("后空翻", 0x21010502, 0, "动作", "需处于趴下状态", True),
    Preset("打招呼", 0x21010507, 0, "动作", "需处于趴下状态", False),
    Preset("停止动作", 0x21010C0B, 0, "动作", "需同时发送指令值 0 和 1，本实现会自动连发两条", False),
    Preset("AI基础步态", 0x2101052A, 0, "AI", "需处于 AI 状态", False),
    Preset("AI跳跃步态", 0x21010529, 0, "AI", "仅用于位姿调整，勿控制运动", True),
    Preset("AI站立步态", 0x2101052C, 0, "AI", "仅用于位姿调整，勿控制运动", True),
    Preset("AI极速步态", 0x2101052E, 0, "AI", "需处于 AI 状态", False),
    Preset("持续运动开", 0x21010C06, -1, "其他", "无轴指令时保持原地踏步", False),
    Preset("持续运动关", 0x21010C06, 2, "其他", "", False),
    Preset("保存数据", 0x21010C01, 0, "其他", "保存前 100 秒数据，清力矩并关闭运动程序", True),
)
BY_NAME = {p.name: p for p in PRESETS}
HEARTBEAT = struct.pack("<III", 0x21040001, 0, 0)
SOFT_STOP = struct.pack("<III", 0x21020C0E, 0, 0)


def preset_packets(preset):
    values = (0, 1) if preset.name == "停止动作" else (preset.value,)
    return tuple(struct.pack("<III", preset.code, n & 0xFFFFFFFF, 0) for n in values)


def velocity_packets(values):
    return tuple(struct.pack("<IIId", code, 8, 1, v) for code, v in zip((0x0140, 0x0145, 0x0141), values))

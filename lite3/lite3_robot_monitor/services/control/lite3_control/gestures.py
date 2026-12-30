"""Starting poses and execution feedback for the vendor's non-AI actions."""

from dataclasses import dataclass
from typing import Optional, Tuple

from .feedback import GREETING, SITTING, STANDING


@dataclass(frozen=True)
class Gesture:
    origin: int
    pose: int
    motion: int
    resting_poses: Tuple[int, ...]
    continuous_gait: Optional[int] = None


# Vendor protocol §1.2.6 and §2.2. The finite new actions can settle in either stable posture.
RESTING = (SITTING, STANDING)
GESTURES = {
    "打招呼": Gesture(SITTING, GREETING, 0, RESTING),
    "翻身": Gesture(SITTING, 11, 0, RESTING),
    "后空翻": Gesture(SITTING, 18, 0, RESTING),
    "向前跳": Gesture(SITTING, SITTING, 11, RESTING),
    "扭身跳": Gesture(STANDING, STANDING, 4, RESTING),
    "太空步": Gesture(STANDING, STANDING, 1, (STANDING,), continuous_gait=12),
}
HIDDEN_TWIST = "扭身体"
FLIP_PAUSE_REASON = "实机等待动作反馈超时，待核对固件。"
PAUSED_GESTURES = {
    "翻身": FLIP_PAUSE_REASON,
    "后空翻": FLIP_PAUSE_REASON,
    HIDDEN_TWIST: "实机曾进入失控保护，待核对固件。",
}
STOP_GESTURE = "停止动作"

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
    "打招呼": Gesture(SITTING, GREETING, 0, (SITTING,)),
    "翻身": Gesture(SITTING, 11, 0, RESTING),
    "后空翻": Gesture(SITTING, 18, 0, RESTING),
    "向前跳": Gesture(SITTING, SITTING, 11, RESTING),
    "扭身跳": Gesture(STANDING, STANDING, 4, RESTING),
    "太空步": Gesture(STANDING, STANDING, 1, (STANDING,), continuous_gait=12),
}
PAUSED_GESTURE = "扭身体"
STOP_GESTURE = "停止动作"

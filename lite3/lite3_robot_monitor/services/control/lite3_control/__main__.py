import logging
import os
from pathlib import Path

from lite3_contracts.config import Runtime, read_json
from lite3_ipc.runtime import run
from .audit import Audit
from .authority import Authority
from .feedback import Feedback
from .interlock import Interlock
from .service import Service
from .transport import MotorOutput

logger = logging.getLogger(__name__)
UNIT_DIRS = (Path("/etc/systemd/system"), Path("/run/systemd/system"))


def commissioned(runtime):
    """Require an active-build authorization written by the host administrator."""
    expected = os.environ.get("LITE3_MOTION_BUILD")
    if not runtime.production or not expected:
        return False
    relative = Path("lite3-control@" + runtime.robot + ".service.d") / "70-motion.conf"
    try:
        if read_json(runtime.root / "manifest.json")["build_id"] != expected:
            return False
        for directory in UNIT_DIRS:
            path = directory / relative
            if path.exists() or path.is_symlink():
                return (
                    not path.is_symlink()
                    and path.is_file()
                    and path.stat().st_uid == 0
                    and path.stat().st_mode & 0o022 == 0
                    and "Environment=LITE3_MOTION_BUILD=" + expected in path.read_text().splitlines()
                )
    except (OSError, ValueError, KeyError, TypeError):
        return False
    return False


def configure_authorization(runtime, settings, lock):
    enabled = commissioned(runtime)
    if enabled and not lock.valid:
        logger.error("运动锁记录无效，保持禁用")
    settings["commissioned"] = enabled and lock.valid
    # The latch survives service restarts. Disabling the channel closes it;
    # restarting an enabled channel still starts without a lease or velocity.
    if runtime.production and not settings["commissioned"] and lock.valid and not lock.locked:
        lock.store(True)


async def main():
    runtime = Runtime()
    settings = runtime.load("control")
    data = runtime.data / "control"
    data.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = Interlock(data / "interlock.json", runtime.robot)
    configure_authorization(runtime, settings, lock)
    feedback = None
    if settings["commissioned"]:
        settings["limits"] = [min(a, b) for a, b in zip(settings["limits"], (0.20, 0.10, 0.30))]
        settings["velocity_seconds"] = min(settings["velocity_seconds"], 0.25)
        feedback = Feedback(runtime.robot)
    output = MotorOutput(runtime.device["motion_ip"], settings["port"], settings["commissioned"])
    authority = Authority(settings, output, lock, Audit(data / "audit.db"), feedback=feedback)
    await Service(runtime, authority).run()


if __name__ == "__main__":
    run(main)

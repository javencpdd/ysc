from lite3_contracts.config import Runtime
from lite3_ipc.runtime import run
from .audit import Audit
from .authority import Authority
from .interlock import Interlock
from .service import Service
from .transport import MotorOutput


async def main():
    runtime = Runtime()
    settings = runtime.load("control")
    data = runtime.data / "control"
    data.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = Interlock(data / "interlock.json", runtime.robot)
    output = MotorOutput(runtime.device["motion_ip"], settings["port"], settings["commissioned"])
    authority = Authority(settings, output, lock, Audit(data / "audit.db"))
    await Service(runtime, authority).run()


if __name__ == "__main__":
    run(main)

from lite3_contracts.config import Runtime
from lite3_ipc.runtime import run
from .broker import Broker
from .receiver import Receiver


async def main():
    runtime = Runtime()
    settings = runtime.load("capture")
    await Broker(runtime, settings, Receiver(runtime, settings)).run()


if __name__ == "__main__":
    run(main)

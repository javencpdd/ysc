from lite3_contracts.config import Runtime
from lite3_ipc.runtime import run
from .supervisor import create_engine
from .service import VideoService


async def main():
    rt = Runtime()
    await VideoService(rt, await create_engine(rt)).run()


if __name__ == "__main__":
    run(main)

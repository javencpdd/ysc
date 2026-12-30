from lite3_contracts.config import Runtime
from lite3_ipc.runtime import run
from .supervisor import Supervisor


async def main():
    await Supervisor(Runtime()).run()


if __name__ == "__main__":
    run(main)

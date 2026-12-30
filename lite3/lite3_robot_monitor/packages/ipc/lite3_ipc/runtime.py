"""Common service lifecycle. Health traffic never holds a device or control lease."""

import asyncio
import logging
import signal
import time
import uuid

from lite3_contracts.errors import Problem
from .client import Client

logger = logging.getLogger(__name__)


class Health:
    def __init__(self, runtime, service):
        self.service = service
        self.started = time.monotonic_ns()
        self.epoch = uuid.uuid4().hex
        self.client = Client(runtime, "state", "health", timeout=0.5)

    async def report(self, describe):
        try:
            while True:
                try:
                    await self.client.call(
                        "heartbeat",
                        service=self.service,
                        epoch=self.epoch,
                        started_ns=self.started,
                        **describe(),
                    )
                except Problem:
                    # Loss of diagnostics is independent of the data plane.
                    pass
                await asyncio.sleep(1)
        finally:
            self.client.close()


async def serve(listeners, jobs, cleanup=None, stopping=None):
    """Fail a unit on a crashed background task so systemd can restart it."""
    loop = asyncio.get_running_loop()
    stop = stopping or asyncio.Event()
    signals = (signal.SIGINT, signal.SIGTERM) if stopping is None else ()
    for sig in signals:
        loop.add_signal_handler(sig, stop.set)
    tasks = []
    try:
        for listener in listeners:
            await listener.start()
        tasks = [asyncio.create_task(job()) for job in jobs]
        gate = asyncio.create_task(stop.wait())
        tasks.append(gate)
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            if task != gate:
                task.result()
                raise RuntimeError("后台任务提前结束")
    finally:
        for task in tasks:
            task.cancel()
        for listener in reversed(listeners):
            await listener.close()
        await asyncio.gather(*tasks, return_exceptions=True)
        if cleanup:
            await cleanup()
        for sig in signals:
            loop.remove_signal_handler(sig)


def run(main):
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    asyncio.run(main())

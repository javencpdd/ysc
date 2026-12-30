"""Media lifetime is bounded by the set of viewers of one camera.

Only counters and signaling cross this inherited socket. Vendor libraries write
to stdout, so stdio cannot carry the protocol. Losing the parent closes the fd.
"""

import asyncio
import logging
import socket
import sys
from types import SimpleNamespace

from lite3_contracts.errors import Problem
from lite3_ipc.framing import MAX_BYTES, decode, encode
from .pipeline import Pipeline


async def perform(engine, request):
    op = request["op"]
    sid = request.get("sid")
    if op == "offer":
        return await engine.offer(sid, request["profile"])
    if op == "answer":
        await engine.answer(sid, request["sdp"])
    elif op == "release":
        await engine.release(sid)
    elif op == "change":
        await engine.prepare_change(sid, request["profile"])
    elif op != "poll":
        raise Problem("unknown", "不支持的媒体请求")
    return None


async def communicate(link, factory):
    reader, writer = await asyncio.open_connection(sock=link, limit=MAX_BYTES)
    engine = None
    try:
        while True:
            line = await reader.readline()
            if not line:
                return
            request = decode(line)
            if engine is None:
                engine = factory(request["device"], request["settings"])
            output = {}
            try:
                output["data"] = await perform(engine, request)
            except Problem as exc:
                output["error"] = exc.as_dict()
            await engine.poll()
            output["summary"] = engine.describe()
            output["peers"] = {sid: engine.metrics(sid) for sid in engine.peers}
            output["errors"] = {sid: engine.error(sid) for sid in engine.peers if engine.error(sid)}
            writer.write(encode(output))
            await writer.drain()
    finally:
        writer.close()
        if engine:
            await engine.close()


def main():
    try:
        from . import gst

        if not gst.init():
            return 2
    except (OSError, ValueError, ImportError, RuntimeError) as error:
        logging.warning("视频依赖未就绪 (%s)", error)
        return 2
    if sys.argv[1] == "--probe":
        return 0
    link = socket.socket(fileno=int(sys.argv[1]))

    def factory(device, cfg):
        return Pipeline(SimpleNamespace(device=device), cfg, gst)

    try:
        asyncio.run(communicate(link, factory))
    except (OSError, EOFError):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

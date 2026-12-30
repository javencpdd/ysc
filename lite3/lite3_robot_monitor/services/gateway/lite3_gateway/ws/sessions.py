import asyncio
from contextlib import suppress
from dataclasses import asdict

from fastapi import WebSocket, WebSocketDisconnect
from lite3_contracts.errors import Problem, require
from lite3_ipc.framing import decode
from ..auth import identity, same_origin


def validate(ws):
    same_origin(ws, ws.app.state.cfg["tls"])
    return identity(ws)


async def receive_close(ws):
    while True:
        packet = await ws.receive()
        if packet["type"] == "websocket.disconnect":
            return
        # The state channel is push-only.
        await ws.close(code=1008)
        return


async def state_socket(websocket: WebSocket):
    ws = websocket
    try:
        user = validate(ws)
    except Problem:
        await ws.close(code=1008)
        return
    await ws.accept()

    def live():
        try:
            return identity(ws) == user
        except Problem:
            return False

    jobs = [asyncio.create_task(receive_close(ws)), asyncio.create_task(ws.app.state.hub.write(ws, live))]
    try:
        await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for job in jobs:
            job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)
        with suppress(RuntimeError, WebSocketDisconnect, OSError):
            await ws.close(code=1000 if live() else 4001)


async def video_socket(websocket: WebSocket, sid: str):
    ws = websocket
    client = None
    accepted = False
    try:
        user = validate(ws)
        require(user.video, "video", "无视频权限", 403)
        await ws.accept()
        accepted = True
        client = ws.app.state.services.signal()
        who = None
        for expected in ("start", "answer"):
            text = await asyncio.wait_for(ws.receive_text(), timeout=10)
            packet = decode(text.encode() + b"\n")
            require(packet.get("type") == expected and identity(ws) == user, "signal", "信令顺序错误")
            if expected == "start":
                who = user.actor(packet.get("tab"))
            result = await client.call(
                expected,
                actor=asdict(who),
                sid=sid,
                revision=packet.get("revision"),
                sdp=packet.get("sdp"),
                address=ws.client.host if ws.client else None,
            )
            await asyncio.wait_for(ws.send_json(result), 3)
    except (OSError, WebSocketDisconnect, RuntimeError):
        pass
    except (Problem, asyncio.TimeoutError) as exc:
        if accepted:
            with suppress(RuntimeError, WebSocketDisconnect, OSError):
                await ws.send_json(
                    dict(type="error", detail=exc.detail if isinstance(exc, Problem) else "信令超时")
                )
    finally:
        if client:
            client.close()
        with suppress(RuntimeError, WebSocketDisconnect, OSError):
            await ws.close(code=1000 if accepted else 1008)

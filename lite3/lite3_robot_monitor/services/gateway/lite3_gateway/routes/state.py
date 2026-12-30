from dataclasses import asdict
from fastapi import APIRouter, Request
from ..auth import actor, identity
from ..ws.sessions import state_socket

router = APIRouter(tags=["telemetry"])


@router.get("/snapshot")
async def snapshot(request: Request):
    identity(request)
    return await request.app.state.services.read.call("snapshot")


@router.get("/diagnostics")
async def diagnostics(request: Request):
    who = actor(request)
    who.allow("ops")
    data = request.app.state
    results = await data.services.read.call("diagnostics", actor=asdict(who))
    results["gateway"] = data.hub.metrics()
    return results


@router.get("/diagnostics/raw")
async def raw(request: Request):
    who = actor(request)
    who.allow("ops")
    return await request.app.state.services.read.call("raw", actor=asdict(who))


@router.delete("/diagnostics/raw")
async def clear_raw(request: Request):
    who = actor(request)
    who.allow("ops")
    await request.app.state.services.admin.call("clear", actor=asdict(who))
    return {"ok": True}


def connect(app):
    app.add_api_websocket_route("/ws/v2/state", state_socket)

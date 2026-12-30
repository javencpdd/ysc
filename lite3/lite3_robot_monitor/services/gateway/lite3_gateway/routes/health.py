from fastapi import APIRouter, Request
from lite3_contracts.errors import Problem
from ..auth import identity

router = APIRouter(tags=["health"])


@router.get("/live")
async def live(request: Request):
    data = request.app.state
    return {
        "alive": True,
        "build": data.build,
        "robot_id": data.rt.robot,
        "allow_guest": data.cfg["allow_guest"],
    }


@router.get("/health")
async def health(request: Request):
    identity(request)
    data = request.app.state
    try:
        state = await data.services.read.call("health")
    except Problem:
        state = {"ready": False, "active": None, "services": {}, "error": "状态服务不可用"}
    return dict(state, alive=True, build=data.build, robot_id=data.rt.robot)

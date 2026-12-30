from dataclasses import asdict
from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field
from lite3_contracts.errors import require
from ..auth import actor, identity
from ..ws.sessions import video_socket

router = APIRouter(prefix="/video", tags=["video"])


class CreateView(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    camera_id: str = Field(min_length=1, max_length=40)
    profile_id: str = Field(min_length=1, max_length=40)
    request_id: str = Field(min_length=8, max_length=80)


class ChangeView(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    profile_id: str = Field(min_length=1, max_length=40)
    revision: int = Field(ge=1, le=2**31)


async def session(request, op, **body):
    require(identity(request).video, "video", "该账号无视频权限", 403)
    data = request.app.state
    client = (
        data.services.video_info if op in ("cameras", "renew", "stop", "status") else data.services.video
    )
    return await client.call(op, actor=asdict(actor(request)), **body)


@router.get("/cameras")
async def cameras(request: Request):
    return await session(request, "cameras")


@router.post("/sessions")
async def create(body: CreateView, request: Request):
    return await session(request, "create", **body.model_dump())


@router.get("/sessions/{sid}")
async def status(sid: str, request: Request):
    return await session(request, "status", sid=sid)


@router.patch("/sessions/{sid}")
async def change(sid: str, body: ChangeView, request: Request):
    return await session(request, "change", sid=sid, **body.model_dump())


@router.post("/sessions/{sid}/renew")
async def renew(sid: str, request: Request):
    return await session(request, "renew", sid=sid)


@router.delete("/sessions/{sid}")
async def stop(sid: str, request: Request):
    return await session(request, "stop", sid=sid)


def connect(app):
    app.add_api_websocket_route("/ws/v2/video/{sid}/signal", video_socket)

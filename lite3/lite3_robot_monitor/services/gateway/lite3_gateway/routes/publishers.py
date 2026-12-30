from dataclasses import asdict
from typing import Literal
from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field
from ..auth import actor

router = APIRouter(prefix="/publishers", tags=["publishers"])


class Toggle(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    enabled: bool
    revision: str = Field(min_length=1, max_length=72)


@router.get("")
async def publishers(request: Request):
    who = actor(request)
    return await request.app.state.services.publish_read.call("status", actor=asdict(who))


@router.put("/{version}")
async def set_publisher(version: Literal["ros1", "ros2"], body: Toggle, request: Request):
    who = actor(request)
    who.allow("ops")
    return await request.app.state.services.publish.call(
        "set", version=version, actor=asdict(who), **body.model_dump()
    )

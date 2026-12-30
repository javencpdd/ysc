from dataclasses import asdict
from typing import Literal
from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field
from ..auth import actor, identity

router = APIRouter(prefix="/sources", tags=["sources"])


class Preference(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    preferred: Literal["auto", "ros1", "ros2", "sniff"]
    revision: str = Field(min_length=1, max_length=72)


@router.get("")
async def sources(request: Request):
    identity(request)
    return await request.app.state.services.read.call("sources")


@router.put("/preference")
async def preference(body: Preference, request: Request):
    who = actor(request)
    who.allow("ops")
    return await request.app.state.services.admin.call("preference", actor=asdict(who), **body.model_dump())

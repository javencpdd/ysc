from dataclasses import asdict
from typing import List, Literal, Optional
from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field
from ..auth import actor

router = APIRouter(prefix="/control", tags=["control"])


class Command(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)
    generation: Optional[str] = Field(None, max_length=80)
    seq: Optional[int] = Field(None, ge=1, le=2**53 - 1)
    issued_ns: Optional[int] = Field(None, ge=0, lt=2**63)
    confirm: Optional[bool] = None
    name: Optional[str] = Field(None, max_length=60)
    velocity: Optional[List[float]] = Field(None, min_length=3, max_length=3)


@router.get("/{category}")
async def query_control(category: Literal["status", "audit", "presets"], request: Request):
    who = actor(request)
    if category == "audit":
        who.allow("operator", "ops")
    return await request.app.state.services.control_info.call(category, actor=asdict(who))


@router.post("/{action}")
async def control_action(
    action: Literal[
        "stop",
        "estop",
        "clear_estop",
        "acquire",
        "heartbeat",
        "initialize",
        "home",
        "stand",
        "sit",
        "arm",
        "enable_drive",
        "renew",
        "release",
        "preset",
        "velocity",
    ],
    body: Command,
    request: Request,
):
    who = actor(request)
    clients = request.app.state.services
    if action in ("stop", "estop"):
        who.allow("ops", "operator")
        client = clients.stop
    else:
        who.allow("operator")
        client = clients.control
    return await client.call(action, actor=asdict(who), command=body.model_dump(exclude_none=True))

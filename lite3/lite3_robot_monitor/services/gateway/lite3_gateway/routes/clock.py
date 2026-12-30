from dataclasses import asdict

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

from lite3_contracts.errors import require
from ..auth import actor

router = APIRouter(prefix="/clock", tags=["clock"])


class Adjustment(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    epoch_ms: int = Field(ge=1672531200000, lt=4102444800000)
    ticket: str = Field(pattern="^[0-9a-f]{32}$")
    confirmed: bool


@router.get("")
async def clock_status(request: Request):
    return await request.app.state.clock.status(actor(request))


@router.post("/sync")
async def synchronize(body: Adjustment, request: Request):
    who = actor(request)
    who.allow("ops")
    state = request.app.state
    require(state.cfg["tls"] and body.confirmed, "clock_confirm", "需要在 HTTPS 操作台确认校时", 403)
    control = await state.services.control_info.call("status", actor=asdict(who))
    require(
        not control["commissioned"]
        and not control["armed"]
        and not control["held"]
        and control["interlock_valid"]
        and control["locked"],
        "clock_control",
        "请先确认运动控制已停用并锁定",
        409,
    )
    return await state.clock.set(who, body.ticket, body.epoch_ms)

import json

from fastapi import APIRouter, Depends
from sse_starlette.sse import EventSourceResponse

from ..core.security import CurrentUser, current_user
from ..schemas import AssistantCreateIn, AssistantMessageIn
from ..services import assistant as svc
from ..services import inputs

router = APIRouter(prefix="/assistant", tags=["assistant"])
DEFAULT_INPUT = "fixtures/inputs/SYNTHETIC_Dec26_input.xlsx"


@router.post("/sessions")
async def create_session(body: AssistantCreateIn, user: CurrentUser = Depends(current_user)) -> dict:
    path = str(inputs.resolve(body.input_path or DEFAULT_INPUT))
    sid = await svc.get_manager().create(user.username, path)
    return {"id": sid, "role": user.role, "input_path": body.input_path or DEFAULT_INPUT}


@router.post("/sessions/{sid}/messages")
async def send_message(sid: str, body: AssistantMessageIn, user: CurrentUser = Depends(current_user)) -> EventSourceResponse:
    mgr = svc.get_manager()
    mgr.get(sid, user.username)                          # 404 / ownership before the stream opens

    async def gen():
        try:
            async for ev in mgr.send(sid, user.username, body.text, body.page.model_dump() if body.page else None):
                yield {"event": ev["type"], "data": json.dumps(ev, default=str)}
        except svc.AssistantError as e:
            yield {"event": "error", "data": json.dumps({"type": "error", "message": str(e)})}
        yield {"event": "end", "data": "{}"}

    return EventSourceResponse(gen())


@router.delete("/sessions/{sid}")
async def close_session(sid: str, user: CurrentUser = Depends(current_user)) -> dict:
    svc.get_manager().get(sid, user.username)
    await svc.get_manager().close(sid)
    return {"ok": True}

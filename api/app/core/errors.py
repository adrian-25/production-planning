"""Error mapping: the tool layer and services raise their own exceptions; this is the one place that turns them into HTTP answers.
Refusals keep their plain message (scrubbed of server paths and secrets). Anything unexpected becomes a generic 500 with a request id and is logged in full."""
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from moz_planner.agent.session import GateError
from moz_planner.tools import apply_changes as ac
from moz_planner.tools import build_input as bi
from moz_planner.tools import query_output as qo
from moz_planner.tools import run_solver as rs

from ..services import approvals, inputs, jobs
from ..services import assistant as assistant_svc
from .scrub import scrub

log = logging.getLogger("moz.api")

REFUSALS: tuple[tuple[type[Exception], int], ...] = (
    (GateError, 400), (ac.Refused, 409), (rs.RunRefused, 409), (bi.BuildRefused, 409), (qo.QueryError, 400),
    (inputs.UploadRefused, 400), (jobs.JobRefused, 409),
)


def _request_id(request: Request) -> str:
    return getattr(request.state, "request_id", "")


def install(app: FastAPI) -> None:
    def fixed(status: int):
        async def handler(request: Request, exc: Exception) -> JSONResponse:
            return JSONResponse(status_code=status, content={"detail": scrub(exc)})
        return handler

    for exc, status in REFUSALS:
        app.add_exception_handler(exc, fixed(status))

    async def status_error(request: Request, exc: Exception) -> JSONResponse:          # ApprovalError and AssistantError carry their own HTTP status
        return JSONResponse(status_code=getattr(exc, "status", 400), content={"detail": scrub(exc)})

    app.add_exception_handler(approvals.ApprovalError, status_error)
    app.add_exception_handler(assistant_svc.AssistantError, status_error)

    async def unexpected(request: Request, exc: Exception) -> JSONResponse:
        rid = _request_id(request)
        log.error("unhandled %s on %s %s [request %s]", type(exc).__name__, request.method, request.url.path, rid, exc_info=exc)
        return JSONResponse(status_code=500, content={"detail": "Something went wrong on the server. Quote this request id to the engineer.", "request_id": rid},
                            headers={"X-Request-ID": rid})

    app.add_exception_handler(Exception, unexpected)

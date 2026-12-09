"""Request id, security headers and one access-log line per request (method, path without the query string, status, milliseconds, request id).
The query string, the body and the cookie are never logged."""
import logging
import re
import time
import uuid

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

log = logging.getLogger("moz.api")
_VALID_ID = re.compile(r"^[A-Za-z0-9_.\-]{8,64}$")

HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Cache-Control": "no-store",
}


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        incoming = request.headers.get("x-request-id", "")
        rid = incoming if _VALID_ID.match(incoming) else uuid.uuid4().hex[:16]
        request.state.request_id = rid
        t0 = time.perf_counter()
        response = await call_next(request)
        response.headers["X-Request-ID"] = rid
        for k, v in HEADERS.items():
            response.headers.setdefault(k, v)
        log.info("%s %s -> %s in %d ms [request %s]", request.method, request.url.path, response.status_code, (time.perf_counter() - t0) * 1000, rid)
        return response

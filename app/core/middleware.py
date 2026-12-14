import re
import time
import uuid

import structlog
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from app.core.logging import get_logger
from app.utils.responses import error_response

logger = get_logger("http")

QUIET_PATHS = {"/health", "/ready"}
MAX_BODY_BYTES = 5 * 1024 * 1024
SAFE_REQUEST_ID = re.compile(r"[A-Za-z0-9-]{1,64}")

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
}


def get_request_id(request: Request) -> str:
    incoming = request.headers.get("x-request-id", "")
    if SAFE_REQUEST_ID.fullmatch(incoming):
        return incoming
    return uuid.uuid4().hex


def refuse(status: int, code: str, message: str, request_id: str) -> Response:
    response = error_response(status, code, message)
    response.headers["X-Request-ID"] = request_id
    return response


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        request_id = get_request_id(request)
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=request_id)

        content_length = request.headers.get("content-length") or "0"
        if not (content_length.isascii() and content_length.isdigit()):
            return refuse(400, "BAD_REQUEST", "Invalid Content-Length header", request_id)
        if int(content_length) > MAX_BODY_BYTES:
            return refuse(413, "PAYLOAD_TOO_LARGE", "Request body is too large", request_id)

        started = time.perf_counter()
        # A crash anywhere below still gets our JSON shape, a log line and the headers.
        try:
            response = await call_next(request)
        except Exception:
            logger.exception("unhandled_error", path=request.url.path)
            response = error_response(500, "INTERNAL_ERROR", "Something went wrong")
        duration_ms = round((time.perf_counter() - started) * 1000, 1)

        if request.url.path not in QUIET_PATHS:
            logger.info(
                "request",
                method=request.method,
                path=request.url.path,
                status=response.status_code,
                duration_ms=duration_ms,
            )

        response.headers["X-Request-ID"] = request_id
        response.headers.update(SECURITY_HEADERS)
        return response

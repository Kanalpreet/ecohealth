"""Request ids and the global "unexpected error" handler.

Every HTTP response carries an X-Request-ID header. If an endpoint raises an
unexpected exception, the client gets a generic JSON error containing only that
request id; the details (exception and traceback) are logged server-side so the
two can be matched up. Errors FastAPI already handles (HTTPException, 422
validation errors) are not affected.
"""

import logging
import re
import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger("app.errors")

REQUEST_ID_HEADER = "X-Request-ID"
# Accept a caller-supplied id only if it is short and harmless (no log injection).
_SAFE_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")


def _incoming_request_id(scope: Scope) -> str | None:
    for name, value in scope.get("headers", []):
        if name.decode("latin-1").lower() == REQUEST_ID_HEADER.lower():
            candidate = value.decode("latin-1")
            return candidate if _SAFE_REQUEST_ID.fullmatch(candidate) else None
    return None


class RequestIdMiddleware:
    """Pure ASGI middleware: stores the id in request.state and echoes it in a header."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = _incoming_request_id(scope) or uuid.uuid4().hex
        scope.setdefault("state", {})["request_id"] = request_id

        async def send_with_request_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                if REQUEST_ID_HEADER not in headers:
                    headers.append(REQUEST_ID_HEADER, request_id)
            await send(message)

        await self.app(scope, receive, send_with_request_id)


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    request_id = getattr(request.state, "request_id", None) or uuid.uuid4().hex
    # Path only (no query string, which may carry user data). Traceback goes to the log.
    logger.error(
        "Unhandled %s on %s %s (request_id=%s)",
        type(exc).__name__,
        request.method,
        request.url.path,
        request_id,
        exc_info=exc,
    )
    return JSONResponse(
        status_code=500,
        content={
            "error": "internal_server_error",
            "message": "An unexpected error occurred. Please try again later.",
            "request_id": request_id,
        },
        headers={REQUEST_ID_HEADER: request_id},
    )


class UnhandledErrorMiddleware:
    """Turns an unexpected exception into the JSON 500 above INSIDE the middleware stack.

    FastAPI runs an `Exception` handler in its outermost layer, outside CORSMiddleware, so a
    cross-origin frontend would get a 500 without CORS headers: the browser hides it and shows
    a network error. Caught here (inside CORS), the 500 gets CORS and request-id headers.
    If the response had already started (e.g. a stream), the exception is re-raised as before.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        started = False

        async def send_tracking(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, receive, send_tracking)
        except Exception as exc:
            if started:
                raise
            response = await unhandled_exception_handler(Request(scope), exc)
            await response(scope, receive, send)


def safe_validation_errors(errors: list[dict]) -> list[dict]:
    """Keep only location, message and type: never `input` (could be a password), `ctx` or `url`."""
    return [
        {"loc": list(err.get("loc", ())), "msg": str(err.get("msg", "Invalid value")), "type": err.get("type", "value_error")}
        for err in errors
    ]


async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    request_id = getattr(request.state, "request_id", None) or uuid.uuid4().hex
    return JSONResponse(
        status_code=422,
        content={
            "error": "validation_error",
            "message": "The request is invalid.",
            "details": safe_validation_errors(exc.errors()),
            "request_id": request_id,
        },
        headers={REQUEST_ID_HEADER: request_id},
    )


def install_error_handling(app: FastAPI) -> None:
    # Call before adding CORSMiddleware: the middleware added last runs outermost, so the order
    # is CORS -> RequestId -> UnhandledError -> routes.
    app.add_middleware(UnhandledErrorMiddleware)
    app.add_middleware(RequestIdMiddleware)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.add_exception_handler(Exception, unhandled_exception_handler)  # last resort (outside CORS)

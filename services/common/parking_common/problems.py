"""Errors as Problem Details (RFC 9457): application/problem+json with type, title, status, detail.

Raise `Problem(409, "no-copies", "No copies available", detail)` anywhere in a route; the
handlers below also turn 404 of unknown routes, invalid input and unexpected errors into
the same format. Which statuses and types your API uses is part of your contract (O1.3).
"""

from typing import Any

import psycopg
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from . import config
from .jsonlog import log

MEDIA_TYPE = "application/problem+json"
NUL_DETAIL = "Text values must not contain the NUL character (U+0000)"

# the answer to invalid input of this part, set by install(); crash() needs it for the NUL check
_invalid = {"status": 422, "title": "Invalid request data"}


class Problem(Exception):
    def __init__(
        self,
        status: int,
        slug: str,
        title: str,
        detail: str | None = None,
        headers: dict[str, str] | None = None,
        **extra: Any,
    ) -> None:
        super().__init__(title)
        self.status = status
        self.slug = slug
        self.title = title
        self.detail = detail
        self.headers = headers or {}
        self.extra = extra

    def body(self, instance: str) -> dict[str, Any]:
        body: dict[str, Any] = {
            "type": config.PROBLEM_BASE + self.slug,
            "title": self.title,
            "status": self.status,
        }
        if self.detail:
            body["detail"] = self.detail
        body["instance"] = instance
        body.update(self.extra)
        return body

    def response(self, instance: str) -> JSONResponse:
        return JSONResponse(self.body(instance), status_code=self.status, headers=self.headers, media_type=MEDIA_TYPE)


def install(app: FastAPI, *, invalid_status: int = 422, invalid_title: str = "Invalid request data",
            malformed_json: bool = True) -> None:
    """Exception handlers. Invalid input is a choice of each contract: Web answers 400 malformed-json for a
    body that is not JSON and 422 invalid-request otherwise (the defaults); DPC answers 400 invalid-request
    for both (invalid_status=400, invalid_title="Invalid request", malformed_json=False)."""
    _invalid.update(status=invalid_status, title=invalid_title)

    @app.exception_handler(Problem)
    async def on_problem(request: Request, exc: Problem) -> JSONResponse:
        return exc.response(request.url.path)

    @app.exception_handler(HTTPException)
    async def on_http(request: Request, exc: HTTPException) -> JSONResponse:
        slug = {404: "not-found", 405: "method-not-allowed"}.get(exc.status_code, "http-error")
        problem = Problem(exc.status_code, slug, str(exc.detail), headers=dict(exc.headers or {}))
        return problem.response(request.url.path)

    @app.exception_handler(RequestValidationError)
    async def on_invalid(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [
            {"field": ".".join(str(p) for p in e.get("loc", ())), "message": e.get("msg", "")} for e in exc.errors()
        ]

        if malformed_json and any(e.get("type") == "json_invalid" for e in exc.errors()):
            problem = Problem(400, "malformed-json", "Request body is not valid JSON", errors=errors)
        else:
            problem = Problem(invalid_status, "invalid-request", invalid_title, errors=errors)
        return problem.response(request.url.path)

    @app.exception_handler(Exception)
    async def on_crash(request: Request, exc: Exception) -> JSONResponse:
        return crash(request, exc)


def is_nul_text(exc: BaseException) -> bool:
    """psycopg refuses to send a str with U+0000: PostgreSQL text cannot hold it. Such a value came from the
    request (a query parameter or a field of the body), so it is invalid input, not a server error."""
    return isinstance(exc, psycopg.DataError) and "NUL (0x00)" in str(exc)


def nul_text(request: Request) -> JSONResponse:
    log("request.nul_text")
    problem = Problem(_invalid["status"], "invalid-request", _invalid["title"], NUL_DETAIL)
    return problem.response(request.url.path)


def crash(request: Request, exc: Exception) -> JSONResponse:
    """500 for an unexpected error. The middleware calls it itself: the handler of Exception
    runs outside all middleware, and its answer would have no X-Request-ID.
    A NUL character in a text value is the client's error: the answer to invalid input of the part."""
    if is_nul_text(exc):
        return nul_text(request)
    log("request.crash", error=type(exc).__name__)  # the type only: messages may contain data
    return Problem(500, "internal-error", "Internal server error").response(request.url.path)

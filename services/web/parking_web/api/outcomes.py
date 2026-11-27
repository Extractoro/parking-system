"""The HTTP answer of an operation run under an idempotency key (stored or new)."""

from fastapi.responses import JSONResponse

from parking_common.problems import MEDIA_TYPE

from ..application.idempotency import Outcome


def response(outcome: Outcome) -> JSONResponse:
    headers = dict(outcome.headers)
    if outcome.replayed:
        headers["Idempotent-Replayed"] = "true"
    media = MEDIA_TYPE if outcome.status >= 400 else "application/json"
    return JSONResponse(outcome.body, status_code=outcome.status, headers=headers, media_type=media)

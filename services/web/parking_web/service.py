"""Service routes of the Web processes: GET /health (common) and GET /ready."""

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from parking_common import db, lifecycle
from parking_common import service as common

from . import config

router = APIRouter()
router.include_router(common.router)


@router.get("/ready")
async def ready() -> JSONResponse:
    """Readiness: this instance may receive requests (database reachable, not shutting down)."""
    if lifecycle.is_draining():
        return JSONResponse({"status": "draining"}, status_code=503, headers={"Retry-After": "1"})
    if not await db.ping():
        return JSONResponse({"status": "database unavailable"}, status_code=503, headers={"Retry-After": "1"})
    return JSONResponse({"status": "ready", "instance": config.INSTANCE})

"""Service routes of the Web processes: GET /health (common), GET /ready and GET /metrics."""

from fastapi import APIRouter
from fastapi.responses import JSONResponse, PlainTextResponse

from parking_common import db, lifecycle
from parking_common import service as common

from .. import config, metrics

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


@router.get("/metrics", include_in_schema=False)
async def get_metrics() -> PlainTextResponse:
    """Requests by route and status and the latency histogram in the Prometheus text format."""
    return PlainTextResponse(metrics.render(), media_type="text/plain; version=0.0.4")

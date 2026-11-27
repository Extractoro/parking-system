"""Service routes: GET /health (common), GET /metrics and GET /metrics/prom (open, without the token)."""

from fastapi import APIRouter
from fastapi.responses import PlainTextResponse

from parking_common import service as common

from .. import metrics

router = APIRouter()
router.include_router(common.router)  # GET /health: liveness without the database (O1.2 measures its p95)


@router.get("/metrics")
async def get_metrics() -> dict[str, object]:
    return metrics.snapshot()


@router.get("/metrics/prom")
async def get_metrics_prometheus() -> PlainTextResponse:
    return PlainTextResponse(metrics.prometheus(), media_type="text/plain; version=0.0.4")

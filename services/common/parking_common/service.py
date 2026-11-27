"""GET /health of every HTTP process: liveness without the database, so it stays fast under load."""

from fastapi import APIRouter

from . import config

router = APIRouter()


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "instance": config.INSTANCE}

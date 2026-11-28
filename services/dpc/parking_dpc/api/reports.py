"""Routes of DPC lab 4 (O4.2, O4.3, D4.3).

  POST /v1/reports/main/refresh   -> 202 {job: {run, state}}; 409 report-running while a report job runs
  GET  /v1/reports/main           -> {job, published, rows}
  GET  /v1/reports/main/reference -> {published, rows}: the reference over the SAME set as the published run
"""

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Body, Depends, Response
from pydantic import BaseModel, ConfigDict

from ..reports import service
from . import deps

router = APIRouter(prefix="/v1/reports", dependencies=[Depends(deps.require_token)])


class RefreshBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset: Literal["small", "big"] | None = None
    join: Literal["auto", "shuffle"] = "auto"


@router.post("/main/refresh", status_code=202)
async def refresh(response: Response, body: Annotated[RefreshBody | None, Body()] = None) -> dict[str, Any]:
    body = body or RefreshBody()
    result = await service.refresh(body.dataset, body.join)
    response.headers["Location"] = "/v1/reports/main"
    return result


@router.get("/main")
async def get_report() -> dict[str, Any]:
    return await service.report()


@router.get("/main/reference")
async def get_reference() -> dict[str, Any]:
    return await service.reference()

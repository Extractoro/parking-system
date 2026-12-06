"""Routes of DPC lab 6 (O6.1-O6.3).

  POST /v1/tariff/generations {garage_id, owner, generation} -> register a generation for the tariff of a garage
  PUT  /v1/tariff/{garage_id} {minor_per_hour, owner, generation} -> write the tariff with a generation
  GET  /v1/tariff                     -> current tariffs with the generation and owner of the write
  GET  /v1/coordinator                -> owner and generation of the role in etcd (O6.1)
  GET  /v1/history?limit=&garage_id=  -> the operations of the resource, newest first
  GET  /v1/history/check?garage_id=   -> {ok, violations}
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from ..tariff import service
from . import deps

router = APIRouter(prefix="/v1", dependencies=[Depends(deps.require_token)])

OWNER = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")
BIGINT_MAX = 2**63 - 1  # generation is a bigint column (fence, tariff, tariff_history): larger is invalid input
GARAGE = Query(None, min_length=1, max_length=64)


class Registration(BaseModel):
    garage_id: str = Field(min_length=1, max_length=64)
    owner: str = OWNER
    generation: int = Field(gt=0, le=BIGINT_MAX)


class TariffWrite(BaseModel):
    minor_per_hour: int = Field(gt=0, le=10_000_000)
    owner: str = OWNER
    generation: int = Field(gt=0, le=BIGINT_MAX)


@router.post("/tariff/generations")
async def register_generation(body: Registration) -> dict[str, Any]:
    return await service.register_generation(body.garage_id, body.owner, body.generation)


@router.put("/tariff/{garage_id}")
async def write_tariff(garage_id: str, body: TariffWrite) -> dict[str, Any]:
    return await service.write_tariff(garage_id, body.minor_per_hour, body.owner, body.generation)


@router.get("/tariff")
async def list_tariffs() -> dict[str, Any]:
    return await service.tariffs()


@router.get("/coordinator")
async def get_coordinator() -> dict[str, Any]:
    return await service.coordinator()


@router.get("/history")
async def get_history(limit: Annotated[int, Query(ge=1, le=1000)] = 50,
                      garage_id: str | None = GARAGE) -> dict[str, Any]:
    return await service.history(limit, garage_id)


@router.get("/history/check")
async def get_history_check(garage_id: str | None = GARAGE) -> dict[str, Any]:
    return await service.history_check(garage_id)

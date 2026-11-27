"""Routes of DPC lab 2 (O2.1-O2.4).

POST /v1/compute       -> 202 + Location + ComputeJob; a computation already running -> 429 Retry-After
GET  /v1/compute/{id}  -> ComputeJob: state running | done | failed, active_parts, result
GET  /v1/compute       -> the last jobs (the Compute page of the client)
"""

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..compute import jobs
from ..domain import integral
from . import deps

N_MAX = 1_000_000_000


class ComputeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    a: float = Field(ge=0, le=integral.T, description="start hour of the day")
    b: float = Field(ge=0, le=integral.T, description="end hour of the day")
    n: int = Field(ge=1, le=N_MAX, description="number of subintervals")
    workers: Literal[1, 2, 4]
    method: Literal["midpoint", "trapezoid", "simpson"] = "midpoint"
    order: Literal["forward", "reverse"] = "forward"
    mode: Literal["none", "lock", "local"] = "local"
    block: int | None = Field(default=None, ge=1_000, le=10_000_000)
    omax: float = Field(default=integral.OMAX, gt=0, le=100_000)

    @model_validator(mode="after")
    def interval_ok(self) -> ComputeCreate:
        if not self.a < self.b:
            raise ValueError("a must be less than b")
        if self.method == "simpson" and self.n % 2:
            raise ValueError("simpson needs an even n")
        return self


router = APIRouter(prefix="/v1", dependencies=[Depends(deps.require_token)])


@router.post("/compute", status_code=202)
async def create_compute(body: ComputeCreate, response: Response) -> dict[str, Any]:
    job = jobs.submit(body.model_dump(), body.workers)
    response.headers["Location"] = f"/v1/compute/{job.id}"
    return jobs.view(job)


@router.get("/compute/{job_id}")
async def get_compute(job_id: str) -> dict[str, Any]:
    return jobs.view(jobs.get(job_id))


@router.get("/compute")
async def list_compute(limit: int = Query(default=20, ge=1, le=100)) -> dict[str, Any]:
    return {"items": [jobs.view(j) for j in jobs.latest(limit)],
            "running": jobs.state.running.id if jobs.state.running else None}

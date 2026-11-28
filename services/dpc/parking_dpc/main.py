"""The `api` process: `uvicorn parking_dpc.main:app --host 0.0.0.0 --port 8000`.

Layers: api/ (routes) -> application/ and the feature packages -> repo/ (SQL) and domain/ (pure rules).
  O1.1-O1.5, D1.4   api/entries.py, application/entries.py, queue/ (bounded queue, workers, SIGTERM drain),
                    domain/admission.py (the rule), repo/entries.py
  O2.1-O2.4         api/compute.py, compute/ (jobs, process pool), domain/integral.py
  O3.1-O3.4         ray_tasks/entry.py (the Ray task, this image also runs ray-head and ray-worker),
                    queue/dispatcher.py (EXECUTION=ray, IN_FLIGHT_LIMIT), the receiver POST /internal/effects
  O4.2-O4.5, D4.3   api/reports.py, reports/ (spark-runner, pointer, reference), domain/report.py
  O5.1-O5.5         api/panel.py, panel/service.py, domain/panel.py (the same windows without Spark)
  O6.1-O6.3         api/tariff.py, tariff/ (fenced resource, etcd), domain/generation.py; the coordinators
                    are services/coordinator
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from parking_common import db, problems
from parking_common.jsonlog import log

from . import config, middleware
from .api import compute, entries, panel, reports, service, tariff
from .compute import jobs
from .queue import lifecycle
from .queue.admission import Admission


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    await db.open_pool(statement_timeout_ms=config.STATEMENT_TIMEOUT_MS)
    # O1.2, O1.3: the bounded queue and exactly WORKERS workers; D1.4: SIGTERM drains the queue first
    await lifecycle.start()
    jobs.start()  # lab 2: gauges; jobs start on POST /v1/compute
    log("api.started")

    yield

    # D1.4: by now SIGTERM has drained the queue (api.drained); stop the idle workers, then the pool
    await lifecycle.stop()
    await jobs.stop()
    await db.close_pool()
    log("api.stopped")


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
middleware.install(app)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[config.CLIENT_ORIGIN],
    allow_methods=["*"],
    allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
    expose_headers=["Location", "Retry-After", "X-Request-ID"],
)
# O1.2: outermost layer, a full queue is refused before routing (queue/admission.py)
app.add_middleware(Admission)
problems.install(app, invalid_status=400, invalid_title="Invalid request", malformed_json=False)
app.include_router(service.router)
app.include_router(entries.router)
app.include_router(entries.internal_router)  # the effect receiver of lab 3; nginx does not publish the api
app.include_router(compute.router)
app.include_router(reports.router)
app.include_router(panel.router)
app.include_router(tariff.router)

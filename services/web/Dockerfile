# One image for app-a, app-b, app-canary, the gateways, publisher, worker and relay: the command in
# compose.yaml selects the process. Built from the repository root (workspace uv.lock), Python 3.14.
FROM ghcr.io/astral-sh/uv:0.13.1-python3.14-trixie-slim

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PYTHONUNBUFFERED=1 \
    PATH="/srv/.venv/bin:$PATH"
WORKDIR /srv

# dependencies first: this layer is rebuilt only when a pyproject.toml or uv.lock change
COPY pyproject.toml uv.lock ./
COPY services/common/pyproject.toml services/common/
COPY services/web/pyproject.toml services/web/
COPY services/dpc/pyproject.toml services/dpc/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package parking-web --no-install-workspace

COPY services/common/parking_common services/common/parking_common
COPY services/web/parking_web services/web/parking_web
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package parking-web --reinstall-package parking-web --reinstall-package parking-common
RUN mkdir -p /faults

EXPOSE 8000
# lab 6 (O6.3): parking_web/shutdown.py drains on SIGTERM; uvicorn finishes started requests within 25 s
CMD ["uvicorn", "parking_web.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--timeout-graceful-shutdown", "25"]

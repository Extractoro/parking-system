# One image for api, ray-head and ray-worker. A Ray client must have the same Python and Ray versions
# as the cluster, and the workers must import the task code (parking_dpc.raytasks): one image from one
# uv.lock guarantees both. Built from the repository root (workspace uv.lock), Python 3.14.
FROM ghcr.io/astral-sh/uv:0.13.1-python3.14-trixie-slim

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PYTHONUNBUFFERED=1 \
    PATH="/srv/.venv/bin:$PATH"
WORKDIR /srv

COPY pyproject.toml uv.lock ./
COPY services/common/pyproject.toml services/common/
COPY services/web/pyproject.toml services/web/
COPY services/dpc/pyproject.toml services/dpc/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package parking-dpc --no-install-workspace

COPY services/common/parking_common services/common/parking_common
COPY services/dpc/parking_dpc services/dpc/parking_dpc
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package parking-dpc --reinstall-package parking-dpc --reinstall-package parking-common
RUN mkdir -p /data /faults

EXPOSE 8000
CMD ["uvicorn", "parking_dpc.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]

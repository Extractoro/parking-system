"""Settings from environment variables (compose.yaml, .env); one image runs every process."""

import os


def _int(name: str, default: int) -> int:
    return int(os.environ.get(name, default))


def _float(name: str, default: float) -> float:
    return float(os.environ.get(name, default))


INSTANCE = os.environ.get("INSTANCE", "local")

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://app:app@localhost:5432/app")
POOL_MIN = _int("POOL_MIN", 1)
POOL_SIZE = _int("POOL_SIZE", 10)
POOL_TIMEOUT_S = _float("POOL_TIMEOUT_S", 2.0)
STATEMENT_TIMEOUT_MS = _int("STATEMENT_TIMEOUT_MS", 2000)

KAFKA_BOOTSTRAP = os.environ.get("KAFKA_BOOTSTRAP", "localhost:9094")
GROUP_ID = os.environ.get("GROUP_ID", INSTANCE)
REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379/0")
EXTERNAL_URL = os.environ.get("EXTERNAL_URL", "http://localhost:8090")
FLAGS_URL = os.environ.get("FLAGS_URL", "http://localhost:8099")
OIDC_ISSUER = os.environ.get("OIDC_ISSUER", "http://localhost:8180/realms/project")
OIDC_INTERNAL_URL = os.environ.get("OIDC_INTERNAL_URL", OIDC_ISSUER)
CLIENT_ORIGIN = os.environ.get("CLIENT_ORIGIN", "http://localhost:8081")

OTEL_ENABLED = os.environ.get("OTEL_ENABLED", "off") == "on"
OTEL_ENDPOINT = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", "http://localhost:4318")

# experiment modes: what each value changes is yours to write
INVARIANT_MODE = os.environ.get("INVARIANT_MODE", "protected")
# the only level that INVARIANT_MODE=unprotected changes (test data of migration 902)
UNPROTECTED_LEVEL = os.environ.get("UNPROTECTED_LEVEL", "race-test")
RATE_LIMIT_PER_MIN = _int("RATE_LIMIT_PER_MIN", 120)
JWT_REVOCATION = os.environ.get("JWT_REVOCATION", "on") == "on"

# idempotency keys: how long a stored answer is kept, how often and by how much the publisher cleans up
IDEMPOTENCY_TTL_H = _int("IDEMPOTENCY_TTL_H", 24)
IDEMPOTENCY_CLEANUP_S = _float("IDEMPOTENCY_CLEANUP_S", 60.0)
IDEMPOTENCY_CLEANUP_BATCH = _int("IDEMPOTENCY_CLEANUP_BATCH", 1000)

# login sessions (lab 3): lifetime of a token; argon2 checks at once per process
SESSION_TTL_H = _float("SESSION_TTL_H", 8.0)
LOGIN_CONCURRENCY = _int("LOGIN_CONCURRENCY", 4)

# lab 4: the barrier simulator (worker) and the DPC api (relay)
EXTERNAL_ROUTE = os.environ.get("EXTERNAL_ROUTE", "/open")
EXTERNAL_TIMEOUT_S = _float("EXTERNAL_TIMEOUT_S", 10.0)
RETRY_BASE_S = _float("RETRY_BASE_S", 1.0)  # pauses 1, 2, 4, 8, 8, ... s between attempts
RETRY_CAP_S = _float("RETRY_CAP_S", 8.0)
OUTBOX_BATCH = _int("OUTBOX_BATCH", 100)
OUTBOX_IDLE_S = _float("OUTBOX_IDLE_S", 0.2)
DPC_URL = os.environ.get("DPC_URL", "http://localhost:8000")
DPC_TOKEN = os.environ.get("DPC_TOKEN", "dev-token")
DPC_TIMEOUT_S = _float("DPC_TIMEOUT_S", 10.0)

# lab 5: WebSocket tickets, the gateway, the "booking ends in 15 minutes" check of the worker
TICKET_TTL_S = _int("TICKET_TTL_S", 30)
WS_SEND_TIMEOUT_S = _float("WS_SEND_TIMEOUT_S", 5.0)
ENDING_CHECK_S = _float("ENDING_CHECK_S", 60.0)
ENDING_WINDOW_MIN = _int("ENDING_WINDOW_MIN", 15)

# lab 6: feature flags (flagd, OFREP) and the graceful shutdown of app-a/app-b and the gateways (app/serve.py)
FLAGS_CACHE_S = _float("FLAGS_CACHE_S", 5.0)
FLAGS_TIMEOUT_S = _float("FLAGS_TIMEOUT_S", 1.0)
DRAIN_DELAY_S = _float("DRAIN_DELAY_S", 1.0)  # /ready 503 and new requests 503 before the listener closes
GRACEFUL_TIMEOUT_S = _float("GRACEFUL_TIMEOUT_S", 25.0)  # started requests; stop_grace_period is 30 s
WS_CLOSE_SHARE = _float("WS_CLOSE_SHARE", 0.2)  # the gateway closes 20 % of its connections ...
WS_CLOSE_EVERY_S = _float("WS_CLOSE_EVERY_S", 2.0)  # ... every 2 s with 1012
DEBUG_DELAY_MAX_MS = _int("DEBUG_DELAY_MAX_MS", 20000)  # ?debug_delay_ms= (only with FAULTS=on)

PROBLEM_BASE =os.environ.get("PROBLEM_BASE", "https://example.edu/problems/")

FAULTS = os.environ.get("FAULTS", "off") == "on"
FAULT_DIR = os.environ.get("FAULT_DIR", "/faults")

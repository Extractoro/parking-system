"""Settings shared by every process of Web and DPC (environment variables of compose.yaml, .env).

Each part keeps its own settings in its config module and imports these from here.
"""

import os


def env_int(name: str, default: int) -> int:
    return int(os.environ.get(name, default))


def env_float(name: str, default: float) -> float:
    return float(os.environ.get(name, default))


INSTANCE = os.environ.get("INSTANCE", "local")

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://app:app@localhost:5432/app")
POOL_MIN = env_int("POOL_MIN", 1)
POOL_SIZE = env_int("POOL_SIZE", 10)
POOL_TIMEOUT_S = env_float("POOL_TIMEOUT_S", 2.0)
STATEMENT_TIMEOUT_MS = env_int("STATEMENT_TIMEOUT_MS", 2000)  # DPC passes its own default (5000)

PROBLEM_BASE = os.environ.get("PROBLEM_BASE", "https://example.edu/problems/")

FAULTS = os.environ.get("FAULTS", "off") == "on"
FAULT_DIR = os.environ.get("FAULT_DIR", "/faults")

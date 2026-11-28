"""Tests of DPC lab 1 against the running stand (docker compose up -d api, defaults QUEUE_CAPACITY=50,
WORKERS=4, RESOURCE_MODE=locked).

Run from the repository root (any OS; the tests use the sync drivers):
    uv run --only-group test pytest services/dpc/tests -v

DPC_BASE (default http://localhost:8000), API_TOKEN (dev-token) and TEST_DATABASE_URL
(postgresql://app:app@localhost:5432/app) can be overridden. Every test makes its own garage
(t-xxxx, no tariff, so the Web catalog does not list it) and, if needed, its own level, user and
booking rows: these are test fixtures written straight into the database, the service itself
never writes the tables of Web.
"""


import httpx
import psycopg
import pytest
from dpc_support import BASE, DB_URL, TOKEN, make_garage
from psycopg.rows import dict_row


@pytest.fixture(scope="session")
def db():
    with psycopg.connect(DB_URL, autocommit=True, row_factory=dict_row) as conn:
        yield conn


@pytest.fixture(scope="session")
def api():
    with httpx.Client(base_url=BASE, timeout=30, headers={"Authorization": f"Bearer {TOKEN}"}) as client:
        yield client


@pytest.fixture
def garage(db):
    """A garage with 2 spots and one level of 2 spots for bookings."""
    gid = make_garage(db, 2)
    db.execute("INSERT INTO level (id, garage_id, name, spots) VALUES (%s, %s, 'L1', 2)", (f"{gid}-1", gid))
    return gid

"""Tests of Web labs 1-3 against the running stand (docker compose up -d nginx publisher).

Run from the repository root (any OS; the tests use the sync drivers):
    uv run --only-group test pytest services/web/tests -v

WEB_BASE (default http://localhost:8080), APP_A / APP_B (:8001 / :8002) and TEST_DATABASE_URL
(postgresql://app:app@localhost:5432/app) can be overridden. Every run books hours of its own
random future day, so runs do not interfere with each other or with the demo data.

Users: every test user is a new row of app_user inserted here directly (not through the API) with the
argon2id hash of TEST_PASSWORD, then logged in through POST /v1/auth/login; requests carry its token in
`Authorization: Bearer`. The hash was made once with argon2-cffi: `PasswordHasher().hash("test-pass")`.
"""

import random
from datetime import date, timedelta

import httpx
import psycopg
import pytest
from psycopg.rows import dict_row
from web_support import BASE, DB_URL, TestUser, make_user


@pytest.fixture(scope="session")
def db():
    with psycopg.connect(DB_URL, autocommit=True, row_factory=dict_row) as conn:
        yield conn


@pytest.fixture(scope="session")
def api():
    with httpx.Client(base_url=BASE, timeout=10) as client:
        yield client


@pytest.fixture
def day() -> date:
    """A random day far in the future that no other run has used (with high probability).
    Not a day when the clock changes (last Sundays of March and October) nor the day before it,
    so the test day and the next one have 24 hours with one UTC offset."""
    while True:
        d = date(2040, 1, 1) + timedelta(days=random.randrange(0, 365 * 50))
        if not any(x.month in (3, 10) and x.weekday() == 6 and (x + timedelta(days=7)).month != x.month
                   for x in (d, d + timedelta(days=1))):
            return d


@pytest.fixture
def fresh_user(db) -> TestUser:
    """A user with no bookings: the list tests see only their own rows."""
    return make_user(db)


@pytest.fixture(scope="session")
def users(db) -> tuple[TestUser, TestUser]:
    """Two test users of this run; the demo users user1, user2 stay clean for the client."""
    return make_user(db), make_user(db)


@pytest.fixture(scope="session")
def staff(db) -> TestUser:
    return make_user(db, role="staff", prefix="ts")

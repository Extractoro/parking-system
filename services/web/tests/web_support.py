"""Helpers shared by the WEB tests (constants, test data, requests); fixtures are in conftest.py."""

import os
import uuid

import httpx

BASE = os.environ.get("WEB_BASE", "http://localhost:8080")
APP_A = os.environ.get("APP_A", "http://localhost:8001")
APP_B = os.environ.get("APP_B", "http://localhost:8002")
DB_URL = os.environ.get("TEST_DATABASE_URL", "postgresql://app:app@localhost:5432/app")


TEST_PASSWORD = "test-pass"
TEST_PASSWORD_HASH = "$argon2id$v=19$m=65536,t=3,p=4$vkhUgKZZXM9rBCOVlAgdlw$ERIz1Kb2NiHHSPcjNM6xUMfUt5DOgsrB4XycURHXs74"


class TestUser(str):
    """The user id (a str, so it goes straight into SQL parameters) with the token of its session."""

    token: str
    login: str


def login(login: str, password: str, base: str = BASE) -> httpx.Response:
    return httpx.post(f"{base}/v1/auth/login", json={"login": login, "password": password}, timeout=10)


def make_user(db, role: str = "user", prefix: str = "t") -> TestUser:
    user_id = f"{prefix}-{uuid.uuid4().hex[:12]}"
    db.execute(
        "INSERT INTO app_user (id, login, role, password_hash) VALUES (%s, %s, %s, %s)",
        (user_id, user_id, role, TEST_PASSWORD_HASH),
    )
    r = login(user_id, TEST_PASSWORD)
    assert r.status_code == 200, r.text
    user = TestUser(user_id)
    user.token, user.login = r.json()["access_token"], user_id
    return user


def auth(user: TestUser) -> dict[str, str]:
    return {"Authorization": f"Bearer {user.token}"}


def headers(user: TestUser) -> dict[str, str]:
    return {**auth(user), "Idempotency-Key": f"test-{uuid.uuid4()}"}

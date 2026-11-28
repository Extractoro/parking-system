"""Login, logout and the user of a session token (Web lab 3).

Login checks the argon2id hash of app_user.password_hash and creates a row of `session` with
sha256(token) and expires_at = now() + SESSION_TTL_H. The token itself is returned once and never stored.
An unknown login and a wrong password give the same 401, and both run one argon2 verification
(the unknown login against a dummy hash), so the answer time does not tell whether the login exists.
"""

import asyncio
import secrets
from datetime import UTC
from typing import Any

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from parking_common import db
from parking_common.problems import Problem

from .. import config
from ..domain import events
from ..domain.users import User, token_hash
from ..messaging import outbox
from ..repo import sessions as repo

_hasher = PasswordHasher()  # argon2id with the library defaults: m = 64 MiB, t = 3, p = 4
# a hash with the same parameters for logins that do not exist (or users without a password)
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))
# argon2 takes ~64 MiB and tens of ms of CPU per check: at most this many at once per process,
# the rest wait, so a burst of logins neither exhausts memory nor blocks the event loop
_verify_slots = asyncio.Semaphore(config.LOGIN_CONCURRENCY)


def _check(stored: str, password: str) -> bool:
    try:
        return _hasher.verify(stored, password)
    except (VerificationError, InvalidHashError):
        return False


async def _verify(stored: str | None, password: str) -> bool:
    real = stored is not None and stored.startswith("$argon2")
    async with _verify_slots:
        ok = await asyncio.to_thread(_check, stored if real else _DUMMY_HASH, password)
    return ok and real


def user_json(row: dict[str, Any] | User) -> dict[str, Any]:
    if isinstance(row, User):
        return {"id": row.id, "login": row.login, "name": row.login, "role": row.role}
    return {"id": row["id"], "login": row["login"], "name": row["login"], "role": row["role"]}


async def login(login_name: str, password: str) -> dict[str, Any]:
    async with db.connection() as conn, conn.transaction():
        row = await repo.user_by_login(conn, login_name)
    # the hash is checked outside the transaction: no connection is held while argon2 runs
    if not await _verify(row["password_hash"] if row else None, password):
        raise Problem(401, "invalid-credentials", "Invalid login or password", "Check the login and the password")

    token = secrets.token_urlsafe(32)  # 32 random bytes -> 43 characters of base64url
    async with db.connection() as conn, conn.transaction():
        expires_at = await repo.create(conn, token_hash(token), row["id"], config.SESSION_TTL_H)
    return {
        "access_token": token,
        "token_type": "Bearer",
        "expires_at": expires_at.astimezone(UTC).isoformat().replace("+00:00", "Z"),
        "user": user_json(row),
    }


async def logout(token: str) -> None:
    """Deletes the session of the token. Safe to repeat: an already deleted or expired one is fine too.

    Lab 5: in the same transaction the message session.revoked {session_token_hash} goes to the outbox
    (topic notifications); every gateway closes the WebSocket connections opened with tickets of this
    session with code 1008. Other sessions of the same user keep their connections."""
    session_hash = token_hash(token)
    async with db.connection() as conn, conn.transaction():
        user_id = await repo.delete(conn, session_hash)
        if user_id is not None:  # a repeated logout deleted nothing and sends nothing
            await outbox.add_message(conn, events.SESSION_REVOKED, user_id,
                                     {"user_id": user_id, "session_token_hash": session_hash})


async def user_of_token(token: str) -> User | None:
    """The user of a live session; None for an unknown, logged out or expired token."""
    async with db.connection() as conn, conn.transaction():
        row = await repo.user_of_live_session(conn, token_hash(token))
    return User(**row) if row else None


async def cleanup_expired_sessions(batch: int) -> int:
    """Delete expired sessions in batches of `batch` rows (they are refused anyway; this keeps the table small)."""
    total = 0
    while True:
        async with db.connection() as conn, conn.transaction():
            deleted = await repo.delete_expired(conn, batch)
        total += deleted
        if deleted < batch:
            return total

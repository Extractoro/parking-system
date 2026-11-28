"""One-time tickets of the WebSocket channel (Web lab 5, O5.1).

The browser cannot send Authorization in a WebSocket handshake, and the session token must not go into a
URL (logs of nginx, history). So the client trades its session for a ticket: 32 random bytes, valid
TICKET_TTL_S (30 s), only sha256 of it is stored with the user and the hash of the session token. The
gateway redeems it before accept() (`redeem`): one UPDATE marks it used, so a ticket opens one
connection at most, and the connection belongs to that session (logout closes it, session.revoked).
"""

import secrets
from datetime import UTC
from typing import Any

from parking_common import db

from .. import config
from ..domain.users import token_hash
from ..repo import tickets as repo


async def create(user_id: str, session_token: str) -> dict[str, Any]:
    ticket = secrets.token_urlsafe(32)
    async with db.connection() as conn, conn.transaction():
        expires_at = await repo.insert(conn, token_hash(ticket), user_id, token_hash(session_token),
                                       config.TICKET_TTL_S)
    return {
        "ticket": ticket,
        "expires_in": config.TICKET_TTL_S,
        "expires_at": expires_at.astimezone(UTC).isoformat().replace("+00:00", "Z"),
    }


async def redeem(ticket: str) -> dict | None:
    """The user, the session and its end for a valid unused ticket of a live session; marks it used."""
    async with db.connection() as conn, conn.transaction():
        return await repo.redeem(conn, token_hash(ticket))


async def cleanup_expired(batch: int) -> int:
    """Delete expired tickets in batches (a used or expired ticket is refused anyway)."""
    total = 0
    while True:
        async with db.connection() as conn, conn.transaction():
            deleted = await repo.delete_expired(conn, batch)
        total += deleted
        if deleted < batch:
            return total

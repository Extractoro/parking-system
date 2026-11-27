"""The user of a request and the hash under which tokens (sessions, tickets) are stored."""

import hashlib
from dataclasses import dataclass


@dataclass(frozen=True)
class User:
    id: str
    login: str
    role: str


def token_hash(token: str) -> str:
    """Only sha256 of a token is stored: a leaked table does not give working tokens."""
    return hashlib.sha256(token.encode()).hexdigest()

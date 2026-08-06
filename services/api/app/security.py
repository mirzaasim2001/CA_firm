"""Password hashing and session tokens, on the standard library only.

scrypt and hmac cover this without pulling in passlib/bcrypt/PyJWT. Tokens are
signed, not encrypted - they carry a user id and an expiry, nothing secret.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time

from fastapi import Depends, HTTPException, Request, status

from . import db
from .config import settings

_SCRYPT = dict(n=2**14, r=8, p=1, dklen=32)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    key = hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT)
    return f"scrypt${base64.b64encode(salt).decode()}${base64.b64encode(key).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, salt_b64, key_b64 = stored.split("$")
        if algo != "scrypt":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(key_b64)
    except (ValueError, TypeError):
        return False
    candidate = hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT)
    return hmac.compare_digest(candidate, expected)


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _unb64url(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def issue_token(user_id: str) -> str:
    payload = {"sub": user_id, "exp": int(time.time()) + settings.session_ttl_seconds}
    body = _b64url(json.dumps(payload, separators=(",", ":")).encode())
    sig = hmac.new(settings.auth_secret.encode(), body.encode(), hashlib.sha256).digest()
    return f"{body}.{_b64url(sig)}"


def read_token(token: str) -> str | None:
    """Return the user id, or None if the token is forged or expired."""
    try:
        body, sig_b64 = token.split(".")
    except ValueError:
        return None

    expected = hmac.new(
        settings.auth_secret.encode(), body.encode(), hashlib.sha256
    ).digest()
    if not hmac.compare_digest(_unb64url(sig_b64), expected):
        return None

    try:
        payload = json.loads(_unb64url(body))
    except (ValueError, TypeError):
        return None

    if payload.get("exp", 0) < time.time():
        return None
    return payload.get("sub")


SESSION_COOKIE = "ca_session"


async def current_user(request: Request) -> dict:
    """FastAPI dependency. Accepts the session cookie or a bearer token."""
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        auth = request.headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            token = auth[7:]

    user_id = read_token(token) if token else None
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated"
        )

    row = await db.fetchrow(
        "SELECT id, email, full_name, membership_no FROM app_user WHERE id = $1",
        user_id,
    )
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="User no longer exists"
        )
    return dict(row)


CurrentUser = Depends(current_user)

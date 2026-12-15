"""Password hashing (scrypt, stdlib) and signed session tokens."""
import base64
import hashlib
import hmac
import os
from datetime import datetime, timedelta, timezone

import jwt

from .config import get_settings

COOKIE_NAME = "afin_session"
_N, _R, _P = 2**15, 8, 1


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, maxmem=2**26, dklen=32)
    return f"scrypt${_N}${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def verify_password(password: str, stored: str | None) -> bool:
    if not stored:
        return False
    try:
        scheme, n, salt, digest = stored.split("$")
        if scheme != "scrypt":
            return False
        actual = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=_R, p=_P,
                                maxmem=2**26, dklen=32)
        return hmac.compare_digest(actual, base64.b64decode(digest))
    except (ValueError, TypeError):
        return False


TEMPORARY_MIN = 8


def temporary_password_problem(password: str) -> str | None:
    """A password an administrator hands out. The person must replace it at first sign-in."""
    if len(password) < TEMPORARY_MIN:
        return f"A temporary password needs at least {TEMPORARY_MIN} characters"
    return None


def password_problem(password: str) -> str | None:
    if len(password) < 12:
        return "Password must be at least 12 characters"
    if password.lower() == password or not any(c.isdigit() for c in password):
        return "Password needs an upper-case letter and a digit"
    return None


def create_token(user_id: str) -> str:
    s = get_settings()
    now = datetime.now(timezone.utc)
    return jwt.encode({"sub": user_id, "iat": now, "exp": now + timedelta(minutes=s.session_minutes)},
                      s.secret_key, algorithm="HS256")


def read_token(token: str) -> str | None:
    try:
        return jwt.decode(token, get_settings().secret_key, algorithms=["HS256"])["sub"]
    except jwt.PyJWTError:
        return None

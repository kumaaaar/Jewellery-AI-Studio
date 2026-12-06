"""Login ID + password. Passwords are stored as salted PBKDF2 hashes. No public sign-up:
an admin creates accounts (scripts/create_user.py or the Admin page)."""
import hashlib
import hmac
import os
import time

ITER = 240_000
_FAILS: dict[str, list[float]] = {}


def hash_password(pw: str) -> str:
    salt = os.urandom(16)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, ITER)
    return f"pbkdf2${ITER}${salt.hex()}${h.hex()}"


def check_password(pw: str, stored: str) -> bool:
    try:
        _, it, salt, h = stored.split("$")
        calc = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), int(it))
        return hmac.compare_digest(calc.hex(), h)
    except (ValueError, TypeError):
        return False


def locked_out(username: str, now: float | None = None) -> bool:
    now = now or time.time()
    recent = [t for t in _FAILS.get(username.lower(), []) if now - t < 900]
    _FAILS[username.lower()] = recent
    return len(recent) >= 5   # 5 wrong tries -> 15 minutes


def record_failure(username: str) -> None:
    _FAILS.setdefault(username.lower(), []).append(time.time())


def clear_failures(username: str) -> None:
    _FAILS.pop(username.lower(), None)

"""Password hashes: scrypt from the standard library, no new dependency.

Stored as scrypt$N$r$p$salt$hash, salt and hash in base64. About 32 MB and a tenth
of a second to check on a laptop, so guessing is slow; the API also locks an
account after a few failures (auth_api.py).
"""

import base64
import hashlib
import hmac
import secrets

N, R, P = 2**15, 8, 1
MAXMEM = 64 * 1024 * 1024
LENGTH = 32
MIN_LENGTH, MAX_LENGTH = 12, 256


class WeakPassword(ValueError):
    pass


def check_strength(password: str) -> None:
    if len(password) < MIN_LENGTH:
        raise WeakPassword(f"A password needs {MIN_LENGTH} characters or more.")
    if len(password) > MAX_LENGTH:
        raise WeakPassword(f"A password can have at most {MAX_LENGTH} characters.")
    if len(set(password)) < 5:
        raise WeakPassword("A password needs more different characters.")


def _derive(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, maxmem=MAXMEM,
                          dklen=LENGTH)


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def hash_password(password: str) -> str:
    check_strength(password)
    salt = secrets.token_bytes(16)
    return f"scrypt${N}${R}${P}${_b64(salt)}${_b64(_derive(password, salt, N, R, P))}"


def verify_password(password: str, stored: str) -> bool:
    """False for a wrong password or a hash this code did not write."""
    try:
        kind, n, r, p, salt, expected = stored.split("$")
        if kind != "scrypt" or len(password) > MAX_LENGTH:
            return False
        got = _derive(password, base64.b64decode(salt), int(n), int(r), int(p))
        return hmac.compare_digest(got, base64.b64decode(expected))
    except (ValueError, TypeError):
        return False


# Checked when no officer matches, so the answer takes as long as a real check.
DUMMY = f"scrypt${N}${R}${P}${_b64(bytes(16))}${_b64(bytes(LENGTH))}"

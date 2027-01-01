import hashlib
import hmac
import re
import secrets
from datetime import timedelta

from . import config, timeutil


EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def hash_password(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password, stored):
    try:
        _, salt, digest = stored.split("$")
        actual = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1, dklen=32)
    except ValueError:
        return False
    return hmac.compare_digest(actual.hex(), digest)


# Checked when the email is unknown, so a wrong email takes as long as a wrong password.
DUMMY_HASH = hash_password(secrets.token_hex(8))


def _digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def start_login(conn, user_id):
    token = secrets.token_urlsafe(32)
    expires = timeutil.iso(timeutil.now() + timedelta(days=config.LOGIN_DAYS))
    conn.execute("DELETE FROM logins WHERE expires_at < ?", (timeutil.iso(timeutil.now()),))
    conn.execute("INSERT INTO logins (token_hash, user_id, expires_at) VALUES (?, ?, ?)", (_digest(token), user_id, expires))
    return token


def find_user(conn, token):
    return conn.execute(
        "SELECT u.* FROM logins l JOIN users u ON u.id = l.user_id WHERE l.token_hash = ? AND l.expires_at > ?",
        (_digest(token), timeutil.iso(timeutil.now())),
    ).fetchone()


def end_login(conn, token):
    conn.execute("DELETE FROM logins WHERE token_hash = ?", (_digest(token),))

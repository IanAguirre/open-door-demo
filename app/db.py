import sqlite3
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('customer', 'pro', 'admin')),
    timezone TEXT NOT NULL DEFAULT 'UTC',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS logins (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS professionals (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL DEFAULT '',
    bio TEXT NOT NULL DEFAULT '',
    specialties TEXT NOT NULL DEFAULT '',
    languages TEXT NOT NULL DEFAULT '',
    country TEXT NOT NULL DEFAULT '',
    license_no TEXT NOT NULL DEFAULT '',
    price_cents INTEGER NOT NULL DEFAULT 5000,
    session_minutes INTEGER NOT NULL DEFAULT 50,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'suspended'))
);
-- Weekly hours, in the professional's own time zone (weekday 0 = Monday).
CREATE TABLE IF NOT EXISTS availability (
    pro_id INTEGER NOT NULL REFERENCES professionals(user_id) ON DELETE CASCADE,
    weekday INTEGER NOT NULL CHECK (weekday BETWEEN 0 AND 6),
    start_min INTEGER NOT NULL,
    end_min INTEGER NOT NULL,
    PRIMARY KEY (pro_id, weekday)
);
CREATE TABLE IF NOT EXISTS payouts (
    id INTEGER PRIMARY KEY,
    pro_id INTEGER NOT NULL REFERENCES users(id),
    amount_cents INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS appointments (
    id INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES users(id),
    pro_id INTEGER NOT NULL REFERENCES users(id),
    start_utc TEXT NOT NULL,
    end_utc TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending_payment', 'confirmed', 'completed', 'cancelled')),
    price_cents INTEGER NOT NULL,
    fee_cents INTEGER NOT NULL,
    hold_expires_at TEXT,
    cancel_reason TEXT NOT NULL DEFAULT '',
    payout_id INTEGER REFERENCES payouts(id),
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS appointments_by_pro ON appointments (pro_id, start_utc);
CREATE INDEX IF NOT EXISTS appointments_by_customer ON appointments (customer_id, start_utc);
CREATE TABLE IF NOT EXISTS payments (
    id INTEGER PRIMARY KEY,
    appointment_id INTEGER NOT NULL UNIQUE REFERENCES appointments(id),
    amount_cents INTEGER NOT NULL,
    currency TEXT NOT NULL,
    provider TEXT NOT NULL,
    provider_ref TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('paid', 'refunded')),
    created_at TEXT NOT NULL
);
-- Session room traffic: chat lines, and short-lived video call set-up messages.
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY,
    appointment_id INTEGER NOT NULL REFERENCES appointments(id),
    sender_id INTEGER NOT NULL REFERENCES users(id),
    kind TEXT NOT NULL CHECK (kind IN ('chat', 'signal')),
    body TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS messages_by_appointment ON messages (appointment_id, id);
"""


def connect(path):
    conn = sqlite3.connect(str(path), timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init(path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = connect(path)
    try:
        conn.executescript(SCHEMA)
    finally:
        conn.close()


@contextmanager
def transaction(conn):
    """Group several changes so they all happen or none do, and lock out other writers."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")

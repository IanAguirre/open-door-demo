import sqlite3
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('customer', 'pro')),
    timezone TEXT NOT NULL DEFAULT 'UTC',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS logins (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at TEXT NOT NULL
);
-- The site belongs to one therapist; this holds her public profile and video link.
CREATE TABLE IF NOT EXISTS professionals (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL DEFAULT '',
    bio TEXT NOT NULL DEFAULT '',
    specialties TEXT NOT NULL DEFAULT '',
    languages TEXT NOT NULL DEFAULT '',
    country TEXT NOT NULL DEFAULT '',
    meeting_url TEXT NOT NULL DEFAULT ''
);
-- The session lengths she offers, each with its price.
CREATE TABLE IF NOT EXISTS session_types (
    minutes INTEGER PRIMARY KEY,
    price_cents INTEGER NOT NULL
);
-- Packages of prepaid sessions on offer, by number of sessions.
CREATE TABLE IF NOT EXISTS package_types (
    sessions INTEGER PRIMARY KEY,
    price_cents INTEGER NOT NULL
);
-- Packages clients have bought. Sessions booked from one point back to it.
CREATE TABLE IF NOT EXISTS packages (
    id INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES users(id),
    sessions INTEGER NOT NULL,
    minutes INTEGER NOT NULL,
    price_cents INTEGER NOT NULL,
    currency TEXT NOT NULL,
    provider TEXT NOT NULL,
    provider_ref TEXT NOT NULL,
    created_at TEXT NOT NULL
);
-- Signed online therapy consent forms. A client's newest one is the one in force.
CREATE TABLE IF NOT EXISTS consents (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    version TEXT NOT NULL,
    full_name TEXT NOT NULL,
    date_of_birth TEXT NOT NULL,
    email TEXT NOT NULL,
    phone TEXT NOT NULL,
    session_address TEXT NOT NULL,
    emergency_contact TEXT NOT NULL,
    nearest_hospital TEXT NOT NULL,
    fees TEXT NOT NULL,
    signing_as TEXT NOT NULL CHECK (signing_as IN ('client', 'guardian')),
    signature TEXT NOT NULL,
    signed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS consents_by_user ON consents (user_id, id);
-- The hours the therapist has marked as open on her calendar: one row per unbroken stretch,
-- with the date and the minutes after midnight in her own time zone.
CREATE TABLE IF NOT EXISTS open_hours (
    day TEXT NOT NULL,
    start_min INTEGER NOT NULL,
    end_min INTEGER NOT NULL,
    PRIMARY KEY (day, start_min)
);
-- Small site-wide values, such as the therapist's approval to create Google Meet meetings.
CREATE TABLE IF NOT EXISTS settings (
    name TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS appointments (
    id INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES users(id),
    pro_id INTEGER NOT NULL REFERENCES users(id),
    start_utc TEXT NOT NULL,
    end_utc TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending_payment', 'confirmed', 'completed', 'cancelled')),
    price_cents INTEGER NOT NULL,
    package_id INTEGER REFERENCES packages(id),
    meeting_url TEXT NOT NULL DEFAULT '',
    hold_expires_at TEXT,
    cancel_reason TEXT NOT NULL DEFAULT '',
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
-- Chat between the client and the therapist about one appointment.
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY,
    appointment_id INTEGER NOT NULL REFERENCES appointments(id),
    sender_id INTEGER NOT NULL REFERENCES users(id),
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

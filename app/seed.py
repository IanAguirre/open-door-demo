"""Starting data for trying the site: the therapist's account and one sample client.

The therapist profile is taken from Dr Lappeman's published university profile and her prices
from her rates sheet. No hours are marked open: clients cannot book until she marks some on
her calendar. The sample client is fictional.
"""
from datetime import timedelta

from . import config, consent, db, security, timeutil

DEMO_LOGINS = (
    ("Client", "customer@example.com"),
    ("Therapist", "pro@example.com"),
)

THERAPIST = {
    "name": "Dr Maura Lappeman",
    "email": "pro@example.com",
    "timezone": "Africa/Johannesburg",
    "title": "Clinical psychologist",
    "country": "South Africa",
    "languages": "English",
    "specialties": "Trauma, Community psychology",
    "bio": "Clinical psychologist with a PhD in Clinical Psychology from Stellenbosch University and an MA in "
    "Clinical Psychology from the University of Cape Town. In private practice since 2015.\n\n"
    "Sessions are held in English, by video.",
}
# Minutes: price in cents, and sessions in a package: price in cents.
SESSION_PRICES = {25: 12700, 50: 24700}
PACKAGE_PRICES = {3: 69300, 6: 123100, 12: 231200}

SAMPLE_CLIENT_CONSENT = {
    "full_name": "Alex Morgan",
    "date_of_birth": "1990-01-01",
    "email": "customer@example.com",
    "phone": "+000 000 0000 (sample)",
    "session_address": "Sample address, Kuwait City",
    "emergency_contact": "Sam Morgan, sibling, +000 000 0001 (sample)",
    "nearest_hospital": "Sample Hospital, Kuwait City",
    "signing_as": "client",
    "signature": "Alex Morgan",
}


def _add_user(conn, email, name, role, zone, password_hash, created):
    cursor = conn.execute(
        "INSERT INTO users (email, password_hash, name, role, timezone, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (email, password_hash, name, role, zone, created),
    )
    return cursor.lastrowid


def _paid_session(conn, customer_id, pro_id, start, minutes, status):
    """A sample session that has been paid for: a finished one for the income page, or one still to come."""
    price = SESSION_PRICES[minutes]
    paid_at = timeutil.iso(start - timedelta(days=2))
    cursor = conn.execute(
        "INSERT INTO appointments (customer_id, pro_id, start_utc, end_utc, status, price_cents, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            customer_id,
            pro_id,
            timeutil.iso(start),
            timeutil.iso(start + timedelta(minutes=minutes)),
            status,
            price,
            paid_at,
        ),
    )
    conn.execute(
        "INSERT INTO payments (appointment_id, amount_cents, currency, provider, provider_ref, status, created_at) "
        "VALUES (?, ?, ?, 'demo', ?, 'paid', ?)",
        (cursor.lastrowid, price, config.CURRENCY, f"demo_sample_{cursor.lastrowid}", paid_at),
    )


def run(path):
    conn = db.connect(path)
    try:
        now = timeutil.now()
        created = timeutil.iso(now)
        password_hash = security.hash_password(config.DEMO_PASSWORD)
        customer_id = _add_user(conn, "customer@example.com", "Alex Morgan", "customer", "UTC", password_hash, created)
        pro_id = _add_user(
            conn, THERAPIST["email"], THERAPIST["name"], "pro", THERAPIST["timezone"], password_hash, created
        )
        conn.execute(
            "INSERT INTO professionals (user_id, title, bio, specialties, languages, country, meeting_url) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                pro_id,
                THERAPIST["title"],
                THERAPIST["bio"],
                THERAPIST["specialties"],
                THERAPIST["languages"],
                THERAPIST["country"],
                config.MEETING_URL,
            ),
        )
        conn.executemany("INSERT INTO session_types (minutes, price_cents) VALUES (?, ?)", SESSION_PRICES.items())
        conn.executemany("INSERT INTO package_types (sessions, price_cents) VALUES (?, ?)", PACKAGE_PRICES.items())
        consent.sign(conn, customer_id, SAMPLE_CLIENT_CONSENT)
        for days_ago in (7, 3):
            _paid_session(conn, customer_id, pro_id, now - timedelta(days=days_ago), 50, "completed")
        # One session still to come, so that there is a session page to open.
        in_two_days = (now + timedelta(days=2)).replace(minute=0, second=0)
        _paid_session(conn, customer_id, pro_id, in_two_days, 50, "confirmed")
    finally:
        conn.close()

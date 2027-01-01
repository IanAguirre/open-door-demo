"""Starting data for trying the site: the therapist's account and one sample client.

The therapist profile is taken from Dr Lappeman's published university profile and her prices
from her rates sheet. Her working hours are a placeholder. The sample client is fictional.
"""
from datetime import timedelta

from . import config, consent, db, payments, scheduling, security, timeutil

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
    "hours": [(day, 9 * 60, 17 * 60) for day in range(5)],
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


def _finished_session(conn, customer_id, pro_id, start, minutes):
    """A paid session in the past, so the income page has something to show."""
    price = SESSION_PRICES[minutes]
    paid_at = timeutil.iso(start - timedelta(days=2))
    cursor = conn.execute(
        "INSERT INTO appointments (customer_id, pro_id, start_utc, end_utc, status, price_cents, created_at) "
        "VALUES (?, ?, ?, ?, 'completed', ?, ?)",
        (customer_id, pro_id, timeutil.iso(start), timeutil.iso(start + timedelta(minutes=minutes)), price, paid_at),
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
        conn.executemany(
            "INSERT INTO availability (pro_id, weekday, start_min, end_min) VALUES (?, ?, ?, ?)",
            [(pro_id, day, start, end) for day, start, end in THERAPIST["hours"]],
        )
        conn.executemany("INSERT INTO session_types (minutes, price_cents) VALUES (?, ?)", SESSION_PRICES.items())
        conn.executemany("INSERT INTO package_types (sessions, price_cents) VALUES (?, ?)", PACKAGE_PRICES.items())
        consent.sign(conn, customer_id, SAMPLE_CLIENT_CONSENT)
        for days_ago in (7, 3):
            _finished_session(conn, customer_id, pro_id, now - timedelta(days=days_ago), 50)
        # One upcoming paid session, booked through the same code a real client uses.
        pro = scheduling.therapist(conn)
        later = [slot for slot in scheduling.available_slots(conn, pro, 50, now) if slot > now + timedelta(hours=26)]
        if later:
            appt_id = scheduling.book_slot(conn, customer_id, 50, timeutil.iso(later[0]), now)
            payments.pay(conn, scheduling.get_appointment(conn, appt_id), now)
    finally:
        conn.close()

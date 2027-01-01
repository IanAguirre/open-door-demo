"""Starting data for trying the site: the therapist's account and one sample client.

The therapist profile is taken from Dr Lappeman's published university profile. The price,
working hours and the client are placeholders; the client is fictional.
"""
from datetime import timedelta

from . import config, db, payments, scheduling, security, timeutil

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
    "price_cents": 6000,
    "session_minutes": 50,
    "hours": [(day, 9 * 60, 17 * 60) for day in range(5)],
    "bio": "Clinical psychologist with a PhD in Clinical Psychology from Stellenbosch University and an MA in "
    "Clinical Psychology from the University of Cape Town. In private practice since 2015.\n\n"
    "Sessions are held in English, by video.",
}


def _add_user(conn, email, name, role, zone, password_hash, created):
    cursor = conn.execute(
        "INSERT INTO users (email, password_hash, name, role, timezone, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (email, password_hash, name, role, zone, created),
    )
    return cursor.lastrowid


def _finished_session(conn, customer_id, pro, start):
    """A paid session in the past, so the income page has something to show."""
    cursor = conn.execute(
        "INSERT INTO appointments (customer_id, pro_id, start_utc, end_utc, status, price_cents, created_at) "
        "VALUES (?, ?, ?, ?, 'completed', ?, ?)",
        (
            customer_id,
            pro["user_id"],
            timeutil.iso(start),
            timeutil.iso(start + timedelta(minutes=pro["session_minutes"])),
            pro["price_cents"],
            timeutil.iso(start - timedelta(days=2)),
        ),
    )
    conn.execute(
        "INSERT INTO payments (appointment_id, amount_cents, currency, provider, provider_ref, status, created_at) "
        "VALUES (?, ?, ?, 'demo', ?, 'paid', ?)",
        (
            cursor.lastrowid,
            pro["price_cents"],
            config.CURRENCY,
            f"demo_sample_{cursor.lastrowid}",
            timeutil.iso(start - timedelta(days=2)),
        ),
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
            "INSERT INTO professionals (user_id, title, bio, specialties, languages, country, price_cents, "
            "session_minutes, meeting_url) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                pro_id,
                THERAPIST["title"],
                THERAPIST["bio"],
                THERAPIST["specialties"],
                THERAPIST["languages"],
                THERAPIST["country"],
                THERAPIST["price_cents"],
                THERAPIST["session_minutes"],
                config.MEETING_URL,
            ),
        )
        conn.executemany(
            "INSERT INTO availability (pro_id, weekday, start_min, end_min) VALUES (?, ?, ?, ?)",
            [(pro_id, day, start, end) for day, start, end in THERAPIST["hours"]],
        )
        pro = scheduling.therapist(conn)
        for days_ago in (7, 3):
            _finished_session(conn, customer_id, pro, now - timedelta(days=days_ago))
        # One upcoming paid session, booked through the same code a real client uses.
        later = [slot for slot in scheduling.available_slots(conn, pro, now) if slot > now + timedelta(hours=26)]
        if later:
            appt_id = scheduling.book_slot(conn, customer_id, timeutil.iso(later[0]), now)
            payments.pay(conn, scheduling.get_appointment(conn, appt_id), now)
    finally:
        conn.close()

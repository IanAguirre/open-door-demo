"""Sample data for trying the site. Every person here is fictional."""
from datetime import timedelta

from . import config, db, payments, scheduling, security, timeutil

DEMO_LOGINS = (
    ("Customer", "customer@example.com"),
    ("Professional", "pro@example.com"),
    ("Administrator", "admin@example.com"),
)

WEEKDAYS_9_TO_5 = [(day, 9 * 60, 17 * 60) for day in range(5)]

PROFESSIONALS = [
    {
        "name": "Sofia Navarro",
        "email": "pro@example.com",
        "timezone": "Europe/Madrid",
        "title": "Clinical psychologist",
        "country": "Spain",
        "languages": "Spanish, English",
        "specialties": "Anxiety, Stress, Relationships",
        "price_cents": 6000,
        "session_minutes": 50,
        "status": "approved",
        "hours": WEEKDAYS_9_TO_5,
        "bio": "I help adults who feel overwhelmed by worry or stress find practical ways to feel steadier. "
        "Sessions are calm, structured and move at your pace.",
    },
    {
        "name": "Omar Haddad",
        "email": "omar@example.com",
        "timezone": "Asia/Dubai",
        "title": "Counselling psychologist",
        "country": "United Arab Emirates",
        "languages": "Arabic, English",
        "specialties": "Depression, Grief, Family",
        "price_cents": 7000,
        "session_minutes": 50,
        "status": "approved",
        "hours": [(day, 10 * 60, 18 * 60) for day in (6, 0, 1, 2, 3)],
        "bio": "I work with people facing loss, low mood and family pressure, in Arabic or English.",
    },
    {
        "name": "Claire Dubois",
        "email": "claire@example.com",
        "timezone": "Europe/Paris",
        "title": "Psychotherapist",
        "country": "France",
        "languages": "French, English",
        "specialties": "Burnout, Self-esteem, Stress",
        "price_cents": 6500,
        "session_minutes": 45,
        "status": "approved",
        "hours": [(day, 12 * 60, 20 * 60) for day in range(4)],
        "bio": "I support professionals recovering from burnout and rebuilding confidence at work and at home.",
    },
    {
        "name": "Daniel Okafor",
        "email": "daniel@example.com",
        "timezone": "Africa/Lagos",
        "title": "Trauma counsellor",
        "country": "Nigeria",
        "languages": "English",
        "specialties": "Trauma, Anxiety",
        "price_cents": 4500,
        "session_minutes": 60,
        "status": "approved",
        "hours": WEEKDAYS_9_TO_5 + [(5, 9 * 60, 13 * 60)],
        "bio": "I offer a steady, respectful space to work through difficult experiences one step at a time.",
    },
    {
        "name": "Lucia Fernandez",
        "email": "lucia@example.com",
        "timezone": "America/Mexico_City",
        "title": "Family therapist",
        "country": "Mexico",
        "languages": "Spanish",
        "specialties": "Couples, Parenting",
        "price_cents": 4000,
        "session_minutes": 50,
        "status": "pending",
        "hours": WEEKDAYS_9_TO_5,
        "bio": "I work with couples and parents who want to communicate better and argue less.",
    },
]


def _add_user(conn, email, name, role, zone, password_hash, created):
    cursor = conn.execute(
        "INSERT INTO users (email, password_hash, name, role, timezone, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (email, password_hash, name, role, zone, created),
    )
    return cursor.lastrowid


def run(path):
    conn = db.connect(path)
    try:
        now = timeutil.now()
        created = timeutil.iso(now)
        password_hash = security.hash_password(config.DEMO_PASSWORD)
        _add_user(conn, "admin@example.com", "Site Administrator", "admin", "UTC", password_hash, created)
        customer_id = _add_user(conn, "customer@example.com", "Alex Morgan", "customer", "UTC", password_hash, created)
        for number, pro in enumerate(PROFESSIONALS, start=1):
            pro_id = _add_user(conn, pro["email"], pro["name"], "pro", pro["timezone"], password_hash, created)
            conn.execute(
                "INSERT INTO professionals (user_id, title, bio, specialties, languages, country, license_no, "
                "price_cents, session_minutes, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    pro_id,
                    pro["title"],
                    pro["bio"],
                    pro["specialties"],
                    pro["languages"],
                    pro["country"],
                    f"SAMPLE-{number:04d}",
                    pro["price_cents"],
                    pro["session_minutes"],
                    pro["status"],
                ),
            )
            conn.executemany(
                "INSERT INTO availability (pro_id, weekday, start_min, end_min) VALUES (?, ?, ?, ?)",
                [(pro_id, day, start, end) for day, start, end in pro["hours"]],
            )

        demo_pro = scheduling.get_pro(conn, conn.execute("SELECT id FROM users WHERE email = 'pro@example.com'").fetchone()[0])
        price = demo_pro["price_cents"]
        # Two finished sessions, so earnings and payouts have something to show.
        for days_ago in (7, 3):
            start = now - timedelta(days=days_ago)
            cursor = conn.execute(
                "INSERT INTO appointments (customer_id, pro_id, start_utc, end_utc, status, price_cents, fee_cents, "
                "created_at) VALUES (?, ?, ?, ?, 'completed', ?, ?, ?)",
                (
                    customer_id,
                    demo_pro["user_id"],
                    timeutil.iso(start),
                    timeutil.iso(start + timedelta(minutes=demo_pro["session_minutes"])),
                    price,
                    scheduling.platform_fee(price),
                    timeutil.iso(start - timedelta(days=2)),
                ),
            )
            conn.execute(
                "INSERT INTO payments (appointment_id, amount_cents, currency, provider, provider_ref, status, created_at) "
                "VALUES (?, ?, ?, 'demo', ?, 'paid', ?)",
                (
                    cursor.lastrowid,
                    price,
                    config.CURRENCY,
                    f"demo_sample_{days_ago}",
                    timeutil.iso(start - timedelta(days=2)),
                ),
            )
        # One upcoming paid session, booked through the same code a real customer uses.
        later = [slot for slot in scheduling.available_slots(conn, demo_pro, now) if slot > now + timedelta(hours=26)]
        if later:
            appt_id = scheduling.book_slot(conn, customer_id, demo_pro["user_id"], timeutil.iso(later[0]), now)
            payments.pay(conn, scheduling.get_appointment(conn, appt_id), now)
    finally:
        conn.close()

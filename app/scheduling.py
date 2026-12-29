"""Bookable times, bookings and the appointment life cycle."""
from datetime import datetime, timedelta

from . import config, db
from .timeutil import UTC, iso, now as utcnow, parse, zone

APPOINTMENT_SQL = """
    SELECT a.*, c.name AS customer_name, p.name AS pro_name, pay.status AS payment_status
    FROM appointments a
    JOIN users c ON c.id = a.customer_id
    JOIN users p ON p.id = a.pro_id
    LEFT JOIN payments pay ON pay.appointment_id = a.id
"""


class BookingError(Exception):
    pass


def platform_fee(price_cents):
    return (price_cents * config.COMMISSION_PERCENT + 50) // 100


def settle(conn, now=None):
    """Release unpaid holds that ran out and mark finished sessions as completed."""
    stamp = iso(now or utcnow())
    conn.execute(
        "UPDATE appointments SET status = 'cancelled', cancel_reason = 'Payment was not completed in time' "
        "WHERE status = 'pending_payment' AND hold_expires_at < ?",
        (stamp,),
    )
    conn.execute("UPDATE appointments SET status = 'completed' WHERE status = 'confirmed' AND end_utc <= ?", (stamp,))


def get_pro(conn, pro_id):
    return conn.execute(
        "SELECT p.*, u.name, u.email, u.timezone FROM professionals p JOIN users u ON u.id = p.user_id WHERE p.user_id = ?",
        (pro_id,),
    ).fetchone()


def get_appointment(conn, appt_id):
    return conn.execute(APPOINTMENT_SQL + " WHERE a.id = ?", (appt_id,)).fetchone()


def appointments_for(conn, column, user_id):
    assert column in ("customer_id", "pro_id")
    return conn.execute(APPOINTMENT_SQL + f" WHERE a.{column} = ? ORDER BY a.start_utc", (user_id,)).fetchall()


def available_slots(conn, pro, now=None):
    """Start times (UTC) a customer can book, built from the professional's weekly hours."""
    now = now or utcnow()
    tz = zone(pro["timezone"])
    minutes = pro["session_minutes"]
    length = timedelta(minutes=minutes)
    earliest = now + timedelta(minutes=config.MIN_NOTICE_MINUTES)
    latest = now + timedelta(days=config.BOOKING_DAYS_AHEAD)
    hours = {
        row["weekday"]: (row["start_min"], row["end_min"])
        for row in conn.execute("SELECT * FROM availability WHERE pro_id = ?", (pro["user_id"],))
    }
    taken = [
        (parse(row["start_utc"]), parse(row["end_utc"]))
        for row in conn.execute(
            "SELECT start_utc, end_utc FROM appointments "
            "WHERE pro_id = ? AND status IN ('pending_payment', 'confirmed') AND end_utc > ?",
            (pro["user_id"], iso(now)),
        )
    ]
    slots = []
    first_day = now.astimezone(tz).date()
    for offset in range(config.BOOKING_DAYS_AHEAD + 2):
        day = first_day + timedelta(days=offset)
        if day.weekday() not in hours:
            continue
        minute, end_minute = hours[day.weekday()]
        while minute + minutes <= end_minute:
            wall = datetime(day.year, day.month, day.day, minute // 60, minute % 60)
            start = wall.replace(tzinfo=tz).astimezone(UTC)
            minute += minutes
            # On the day clocks go forward some wall-clock times do not exist; skip them.
            if start.astimezone(tz).replace(tzinfo=None) != wall:
                continue
            if not earliest <= start <= latest:
                continue
            if any(start < busy_end and start + length > busy_start for busy_start, busy_end in taken):
                continue
            slots.append(start)
    return slots


def book_slot(conn, customer_id, pro_id, start_text, now=None):
    """Hold a time for a customer until they pay. Returns the new appointment id."""
    now = now or utcnow()
    try:
        start = parse(start_text)
    except (TypeError, ValueError):
        raise BookingError("That time is not valid. Please choose another.") from None
    with db.transaction(conn):
        pro = get_pro(conn, pro_id)
        if not pro or pro["status"] != "approved":
            raise BookingError("This professional is not taking bookings right now.")
        # A customer holds one unpaid time at a time, so nobody can block a calendar.
        conn.execute(
            "UPDATE appointments SET status = 'cancelled', cancel_reason = 'Replaced by a newer booking' "
            "WHERE customer_id = ? AND status = 'pending_payment'",
            (customer_id,),
        )
        if start not in available_slots(conn, pro, now):
            raise BookingError("That time has just been taken. Please choose another.")
        price = pro["price_cents"]
        cursor = conn.execute(
            "INSERT INTO appointments (customer_id, pro_id, start_utc, end_utc, status, price_cents, fee_cents, "
            "hold_expires_at, created_at) VALUES (?, ?, ?, ?, 'pending_payment', ?, ?, ?, ?)",
            (
                customer_id,
                pro_id,
                iso(start),
                iso(start + timedelta(minutes=pro["session_minutes"])),
                price,
                platform_fee(price),
                iso(now + timedelta(minutes=config.HOLD_MINUTES)),
                iso(now),
            ),
        )
        return cursor.lastrowid


def room_open(appt, now=None):
    now = now or utcnow()
    if appt["status"] not in ("confirmed", "completed"):
        return False
    opens = parse(appt["start_utc"]) - timedelta(minutes=config.ROOM_OPENS_MINUTES_BEFORE)
    closes = parse(appt["end_utc"]) + timedelta(minutes=config.ROOM_GRACE_MINUTES)
    return (config.DEMO_MODE or now >= opens) and now <= closes

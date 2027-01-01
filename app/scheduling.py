"""Open times, bookings and the appointment life cycle."""
from datetime import date, datetime, timedelta

from . import config, db
from .timeutil import UTC, iso, now as utcnow, parse, zone

APPOINTMENT_SQL = """
    SELECT a.*, c.name AS customer_name, p.name AS pro_name, 
           COALESCE(pay.status, CASE WHEN a.package_id IS NOT NULL THEN 'package' END) AS payment_status
    FROM appointments a
    JOIN users c ON c.id = a.customer_id
    JOIN users p ON p.id = a.pro_id
    LEFT JOIN payments pay ON pay.appointment_id = a.id
"""
# A session counts against its package while it is booked or done; a cancelled one goes back.
PACKAGE_SQL = """
    SELECT p.*, u.name AS customer_name, p.sessions - (
        SELECT COUNT(*) FROM appointments a WHERE a.package_id = p.id AND a.status IN ('confirmed', 'completed')
    ) AS remaining
    FROM packages p JOIN users u ON u.id = p.customer_id
"""


class BookingError(Exception):
    pass


def settle(conn, now=None):
    """Release unpaid holds that ran out and mark finished sessions as completed."""
    stamp = iso(now or utcnow())
    conn.execute(
        "UPDATE appointments SET status = 'cancelled', cancel_reason = 'Payment was not completed in time' "
        "WHERE status = 'pending_payment' AND hold_expires_at < ?",
        (stamp,),
    )
    conn.execute("UPDATE appointments SET status = 'completed' WHERE status = 'confirmed' AND end_utc <= ?", (stamp,))


def therapist(conn):
    """The one therapist this site belongs to: her profile with her name, email and time zone."""
    return conn.execute(
        "SELECT p.*, u.name, u.email, u.timezone FROM professionals p JOIN users u ON u.id = p.user_id "
        "ORDER BY p.user_id LIMIT 1"
    ).fetchone()


def session_types(conn):
    """The session lengths on offer, shortest first, each with its price."""
    return conn.execute("SELECT minutes, price_cents FROM session_types ORDER BY minutes").fetchall()


def package_types(conn):
    """The packages on offer, smallest first, each with its price."""
    return conn.execute("SELECT sessions, price_cents FROM package_types ORDER BY sessions").fetchall()


def packages_of(conn, customer_id):
    """The packages a client has bought, oldest first, each with its sessions still unused."""
    return conn.execute(PACKAGE_SQL + " WHERE p.customer_id = ? ORDER BY p.id", (customer_id,)).fetchall()


def all_packages(conn):
    """Every package sold, newest first, each with its sessions still unused."""
    return conn.execute(PACKAGE_SQL + " ORDER BY p.id DESC").fetchall()


def sessions_left(conn, customer_id):
    return sum(package["remaining"] for package in packages_of(conn, customer_id))


def usable_package(conn, customer_id, minutes):
    """The client's oldest package with a session of this length still unused, or None."""
    for package in packages_of(conn, customer_id):
        if package["minutes"] == minutes and package["remaining"] > 0:
            return package
    return None


def get_appointment(conn, appt_id):
    return conn.execute(APPOINTMENT_SQL + " WHERE a.id = ?", (appt_id,)).fetchone()


def appointments_for(conn, column, user_id):
    assert column in ("customer_id", "pro_id")
    return conn.execute(APPOINTMENT_SQL + f" WHERE a.{column} = ? ORDER BY a.start_utc", (user_id,)).fetchall()


def open_hours(conn, first_day, last_day):
    """The stretches of time marked open from one date to another (both included), in order."""
    return conn.execute(
        "SELECT day, start_min, end_min FROM open_hours WHERE day BETWEEN ? AND ? ORDER BY day, start_min",
        (first_day.isoformat(), last_day.isoformat()),
    ).fetchall()


def set_open_hours(conn, days, stretches):
    """Replace the open hours of these dates with the given stretches: (date, start minute, end minute)."""
    with db.transaction(conn):
        conn.execute(f"DELETE FROM open_hours WHERE day IN ({', '.join('?' for _ in days)})", days)
        conn.executemany("INSERT INTO open_hours (day, start_min, end_min) VALUES (?, ?, ?)", stretches)


def available_slots(conn, pro, minutes, now=None):
    """Start times (UTC) a client can book for a session of this length, inside the hours marked open.

    Sessions start at the start of a calendar block, so a shorter session leaves a break before the next.
    """
    now = now or utcnow()
    tz = zone(pro["timezone"])
    length = timedelta(minutes=minutes)
    earliest = now + timedelta(minutes=config.MIN_NOTICE_MINUTES)
    latest = now + timedelta(days=config.BOOKING_DAYS_AHEAD)
    taken = [
        (parse(row["start_utc"]), parse(row["end_utc"]))
        for row in conn.execute(
            "SELECT start_utc, end_utc FROM appointments "
            "WHERE pro_id = ? AND status IN ('pending_payment', 'confirmed') AND end_utc > ?",
            (pro["user_id"], iso(now)),
        )
    ]
    first_day = now.astimezone(tz).date()
    last_day = first_day + timedelta(days=config.BOOKING_DAYS_AHEAD + 1)
    block = config.CALENDAR_BLOCK_MINUTES
    slots = []
    for row in open_hours(conn, first_day, last_day):
        day = date.fromisoformat(row["day"])
        minute = -(-row["start_min"] // block) * block  # the first block that starts inside this stretch
        while minute + minutes <= row["end_min"]:
            wall = datetime(day.year, day.month, day.day, minute // 60, minute % 60)
            start = wall.replace(tzinfo=tz).astimezone(UTC)
            minute += block
            # On the day clocks go forward some wall-clock times do not exist; skip them.
            if start.astimezone(tz).replace(tzinfo=None) != wall:
                continue
            if not earliest <= start <= latest:
                continue
            if any(start < busy_end and start + length > busy_start for busy_start, busy_end in taken):
                continue
            slots.append(start)
    return slots


def book_slot(conn, customer_id, minutes, start_text, now=None):
    """Book a time for a client. Returns the new appointment id.

    With an unused package session the time is confirmed at once; otherwise it is held until they pay.
    """
    now = now or utcnow()
    try:
        start = parse(start_text)
    except (TypeError, ValueError):
        raise BookingError("That time is not valid. Please choose another.") from None
    with db.transaction(conn):
        pro = therapist(conn)
        if not pro:
            raise BookingError("Bookings are not open yet.")
        offered = conn.execute("SELECT price_cents FROM session_types WHERE minutes = ?", (minutes,)).fetchone()
        if not offered:
            raise BookingError("That session length is not offered. Please choose another.")
        # A client holds one unpaid time at a time, so nobody can block the calendar.
        conn.execute(
            "UPDATE appointments SET status = 'cancelled', cancel_reason = 'Replaced by a newer booking' "
            "WHERE customer_id = ? AND status = 'pending_payment'",
            (customer_id,),
        )
        if start not in available_slots(conn, pro, minutes, now):
            raise BookingError("That time has just been taken. Please choose another.")
        end = iso(start + timedelta(minutes=minutes))
        package = usable_package(conn, customer_id, minutes)
        if package:
            cursor = conn.execute(
                "INSERT INTO appointments (customer_id, pro_id, start_utc, end_utc, status, price_cents, package_id, "
                "created_at) VALUES (?, ?, ?, ?, 'confirmed', 0, ?, ?)",
                (customer_id, pro["user_id"], iso(start), end, package["id"], iso(now)),
            )
        else:
            held_until = iso(now + timedelta(minutes=config.HOLD_MINUTES))
            cursor = conn.execute(
                "INSERT INTO appointments (customer_id, pro_id, start_utc, end_utc, status, price_cents, "
                "hold_expires_at, created_at) VALUES (?, ?, ?, ?, 'pending_payment', ?, ?, ?)",
                (customer_id, pro["user_id"], iso(start), end, offered["price_cents"], held_until, iso(now)),
            )
        return cursor.lastrowid


def room_open(appt, now=None):
    """Whether the session page, with its video link and chat, can be used right now."""
    now = now or utcnow()
    if appt["status"] not in ("confirmed", "completed"):
        return False
    opens = parse(appt["start_utc"]) - timedelta(minutes=config.ROOM_OPENS_MINUTES_BEFORE)
    closes = parse(appt["end_utc"]) + timedelta(minutes=config.ROOM_GRACE_MINUTES)
    return (config.DEMO_MODE or now >= opens) and now <= closes

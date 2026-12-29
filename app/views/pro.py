"""The professional's side: appointments, profile, weekly hours and earnings."""
from decimal import Decimal

from .. import db, payments, scheduling, timeutil
from ..web import HTTPError, split_list

SESSION_LENGTHS = (30, 45, 50, 60, 90)
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def _me(req):
    pro = scheduling.get_pro(req.db, req.user["id"])
    if not pro:
        raise HTTPError(404, "We could not find your professional profile.")
    return pro


def _clean_list(text):
    items = []
    for item in split_list(text):
        if item[:40] not in items:
            items.append(item[:40])
    return ", ".join(items[:8])


def _minutes(text):
    try:
        hours, minutes = text.split(":")
        hours, minutes = int(hours), int(minutes)
    except ValueError:
        return None
    return hours * 60 + minutes if 0 <= hours < 24 and 0 <= minutes < 60 else None


def dashboard(req):
    pro = _me(req)
    now = timeutil.now()
    # Times a customer picked but never paid for are not shown to the professional.
    paid = [a for a in scheduling.appointments_for(req.db, "pro_id", pro["user_id"]) if a["payment_status"]]
    upcoming = [a for a in paid if a["status"] == "confirmed" or scheduling.room_open(a, now)]
    current = {a["id"] for a in upcoming}
    has_hours = req.db.execute("SELECT 1 FROM availability WHERE pro_id = ?", (pro["user_id"],)).fetchone()
    return req.render(
        "pro_dashboard.html",
        pro=pro,
        has_hours=bool(has_hours),
        totals=payments.earnings(req.db, pro["user_id"]),
        upcoming=upcoming,
        past=[a for a in reversed(paid) if a["id"] not in current],
        can_join=lambda a: scheduling.room_open(a, now),
        can_cancel=lambda a: payments.cancel_problem(a, "professional", now) is None,
    )


def profile_form(req, error=None, status=200):
    return req.render(
        "pro_profile.html",
        status=status,
        pro=_me(req),
        error=error,
        lengths=SESSION_LENGTHS,
        timezones=timeutil.TIMEZONES,
    )


def save_profile(req):
    form = req.form
    name = form.get("name", "")
    zone = form.get("timezone", "")
    try:
        price_cents = int((Decimal(form.get("price", "")) * 100).to_integral_value())
        minutes = int(form.get("session_minutes", ""))
    except (ArithmeticError, ValueError):
        price_cents, minutes = 0, 0
    if not 1 <= len(name) <= 80:
        return profile_form(req, "Please enter your name.", 400)
    if not 100 <= price_cents <= 1_000_000:
        return profile_form(req, "Please enter a price per session between 1 and 10,000.", 400)
    if minutes not in SESSION_LENGTHS:
        return profile_form(req, "Please choose a session length from the list.", 400)
    if not timeutil.is_zone(zone):
        return profile_form(req, "Please choose your time zone from the list.", 400)
    with db.transaction(req.db):
        req.db.execute("UPDATE users SET name = ?, timezone = ? WHERE id = ?", (name, zone, req.user["id"]))
        req.db.execute(
            "UPDATE professionals SET title = ?, bio = ?, specialties = ?, languages = ?, country = ?, license_no = ?, "
            "price_cents = ?, session_minutes = ? WHERE user_id = ?",
            (
                form.get("title", "")[:80],
                form.get("bio", "")[:1500],
                _clean_list(form.get("specialties", "")),
                _clean_list(form.get("languages", "")),
                form.get("country", "")[:60],
                form.get("license_no", "")[:60],
                price_cents,
                minutes,
                req.user["id"],
            ),
        )
    return req.redirect("/pro/profile", flash="Your profile was saved.")


def availability_form(req):
    pro = _me(req)
    hours = {
        row["weekday"]: (row["start_min"], row["end_min"])
        for row in req.db.execute("SELECT * FROM availability WHERE pro_id = ?", (pro["user_id"],))
    }
    days = []
    for number, label in enumerate(WEEKDAYS):
        start, end = hours.get(number, (9 * 60, 17 * 60))
        days.append(
            {
                "number": number,
                "label": label,
                "on": number in hours,
                "start": f"{start // 60:02d}:{start % 60:02d}",
                "end": f"{end // 60:02d}:{end % 60:02d}",
            }
        )
    return req.render("pro_availability.html", pro=pro, days=days)


def save_availability(req):
    pro = _me(req)
    rows = []
    for number, label in enumerate(WEEKDAYS):
        if not req.form.get(f"on_{number}"):
            continue
        start = _minutes(req.form.get(f"start_{number}", ""))
        end = _minutes(req.form.get(f"end_{number}", ""))
        if start is None or end is None or end <= start:
            return req.redirect(
                "/pro/availability", flash=f"Check the hours for {label}: the end time must be after the start time."
            )
        rows.append((pro["user_id"], number, start, end))
    with db.transaction(req.db):
        req.db.execute("DELETE FROM availability WHERE pro_id = ?", (pro["user_id"],))
        req.db.executemany("INSERT INTO availability (pro_id, weekday, start_min, end_min) VALUES (?, ?, ?, ?)", rows)
    return req.redirect("/pro/availability", flash="Your working hours were saved.")


def earnings(req):
    pro = _me(req)
    sessions = [
        a for a in reversed(scheduling.appointments_for(req.db, "pro_id", pro["user_id"])) if a["status"] == "completed"
    ]
    return req.render("pro_earnings.html", pro=pro, totals=payments.earnings(req.db, pro["user_id"]), sessions=sessions)

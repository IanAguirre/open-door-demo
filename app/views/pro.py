"""The therapist's side: appointments, clients' consent forms, profile, prices, hours and income."""
from decimal import Decimal
from urllib.parse import urlsplit

from .. import config, consent, db, payments, scheduling, timeutil
from ..web import HTTPError, split_list

SESSION_LENGTHS = (25, 30, 45, 50, 60, 90)
PACKAGE_SIZES = (3, 6, 12)
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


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


def _is_meeting_link(url):
    parts = urlsplit(url)
    return parts.scheme == "https" and bool(parts.netloc) and len(url) <= 300 and not any(c.isspace() for c in url)


def _prices(form, prefix, choices):
    """The prices typed for these choices, in cents, leaving out boxes left empty."""
    prices = {}
    for choice in choices:
        text = form.get(f"{prefix}_{choice}", "")
        if not text:
            continue
        try:
            cents = int((Decimal(text) * 100).to_integral_value())
        except ArithmeticError:
            raise ValueError(text) from None
        if not 100 <= cents <= 10_000_000:
            raise ValueError(text)
        prices[choice] = cents
    return prices


def dashboard(req):
    pro = scheduling.therapist(req.db)
    now = timeutil.now()
    # Times a client picked but never paid for are not shown.
    paid = [a for a in scheduling.appointments_for(req.db, "pro_id", pro["user_id"]) if a["payment_status"]]
    upcoming = [a for a in paid if a["status"] == "confirmed" or scheduling.room_open(a, now)]
    current = {a["id"] for a in upcoming}
    has_hours = req.db.execute("SELECT 1 FROM availability WHERE pro_id = ?", (pro["user_id"],)).fetchone()
    return req.render(
        "pro_dashboard.html",
        pro=pro,
        has_hours=bool(has_hours),
        totals=payments.income(req.db),
        upcoming=upcoming,
        past=[a for a in reversed(paid) if a["id"] not in current],
        can_join=lambda a: scheduling.room_open(a, now),
        can_cancel=lambda a: payments.cancel_problem(a, "therapist", now) is None,
    )


def client_consent(req):
    """A client's signed consent form, with their safety details."""
    signed = consent.newest(req.db, req.params["user_id"])
    if not signed:
        raise HTTPError(404, "This client has not signed a consent form.")
    return req.render(
        "consent.html",
        for_therapist=True,
        editing=False,
        signed=signed,
        values=signed,
        fees=signed["fees"],
        pro=scheduling.therapist(req.db),
    )


def profile_form(req, error=None, status=200):
    return req.render(
        "pro_profile.html",
        status=status,
        pro=scheduling.therapist(req.db),
        error=error,
        lengths=SESSION_LENGTHS,
        prices={row["minutes"]: row["price_cents"] for row in scheduling.session_types(req.db)},
        sizes=PACKAGE_SIZES,
        package_prices={row["sessions"]: row["price_cents"] for row in scheduling.package_types(req.db)},
        timezones=timeutil.TIMEZONES,
    )


def save_profile(req):
    form = req.form
    name = form.get("name", "")
    zone = form.get("timezone", "")
    meeting_url = form.get("meeting_url", "")
    try:
        prices = _prices(form, "price", SESSION_LENGTHS)
        package_prices = _prices(form, "package", PACKAGE_SIZES)
    except ValueError:
        return profile_form(req, "Please enter prices as numbers between 1 and 100,000.", 400)
    if not 1 <= len(name) <= 80:
        return profile_form(req, "Please enter your name.", 400)
    if not prices:
        return profile_form(req, "Please give a price for at least one session length.", 400)
    if package_prices and config.PACKAGE_MINUTES not in prices:
        return profile_form(
            req, f"Packages are for {config.PACKAGE_MINUTES}-minute sessions, so that length needs a price too.", 400
        )
    if not timeutil.is_zone(zone):
        return profile_form(req, "Please choose your time zone from the list.", 400)
    if meeting_url and not _is_meeting_link(meeting_url):
        return profile_form(req, "Please paste the full video meeting link, starting with https://", 400)
    with db.transaction(req.db):
        req.db.execute("UPDATE users SET name = ?, timezone = ? WHERE id = ?", (name, zone, req.user["id"]))
        req.db.execute(
            "UPDATE professionals SET title = ?, bio = ?, specialties = ?, languages = ?, country = ?, "
            "meeting_url = ? WHERE user_id = ?",
            (
                form.get("title", "")[:80],
                form.get("bio", "")[:1500],
                _clean_list(form.get("specialties", "")),
                _clean_list(form.get("languages", "")),
                form.get("country", "")[:60],
                meeting_url,
                req.user["id"],
            ),
        )
        req.db.execute("DELETE FROM session_types")
        req.db.executemany("INSERT INTO session_types (minutes, price_cents) VALUES (?, ?)", prices.items())
        req.db.execute("DELETE FROM package_types")
        req.db.executemany("INSERT INTO package_types (sessions, price_cents) VALUES (?, ?)", package_prices.items())
    return req.redirect("/pro/profile", flash="Your profile was saved.")


def availability_form(req):
    pro = scheduling.therapist(req.db)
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
        rows.append((req.user["id"], number, start, end))
    with db.transaction(req.db):
        req.db.execute("DELETE FROM availability WHERE pro_id = ?", (req.user["id"],))
        req.db.executemany("INSERT INTO availability (pro_id, weekday, start_min, end_min) VALUES (?, ?, ?, ?)", rows)
    return req.redirect("/pro/availability", flash="Your working hours were saved.")


def income(req):
    sessions = [
        a
        for a in reversed(scheduling.appointments_for(req.db, "pro_id", req.user["id"]))
        if a["status"] == "completed" and a["payment_status"] == "paid"
    ]
    return req.render(
        "pro_income.html",
        totals=payments.income(req.db),
        sessions=sessions,
        packages=scheduling.all_packages(req.db),
    )

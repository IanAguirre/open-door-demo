"""The therapist's side: appointments, clients' consent forms, profile, prices, hours, video and income."""
import hmac
import logging
import secrets
from datetime import date, timedelta
from decimal import Decimal
from urllib.parse import urlsplit

from starlette.responses import RedirectResponse

from .. import config, consent, db, google_meet, payments, scheduling, timeutil
from ..web import HTTPError, set_cookie, split_list

log = logging.getLogger(__name__)
BLOCK = config.CALENDAR_BLOCK_MINUTES
# The blocks shown on the calendar, as minutes after midnight.
GRID = range(config.CALENDAR_FIRST_HOUR * 60, config.CALENDAR_LAST_HOUR * 60, BLOCK)

SESSION_LENGTHS = (25, 30, 45, 50, 60, 90)
PACKAGE_SIZES = (3, 6, 12)


def _clean_list(text):
    items = []
    for item in split_list(text):
        if item[:40] not in items:
            items.append(item[:40])
    return ", ".join(items[:8])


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
    today = now.date()
    has_hours = scheduling.open_hours(req.db, today, today + timedelta(days=config.BOOKING_DAYS_AHEAD))
    has_video = bool(pro["meeting_url"]) or (google_meet.configured() and google_meet.saved_approval(req.db))
    return req.render(
        "pro_dashboard.html",
        pro=pro,
        has_hours=bool(has_hours),
        has_video=bool(has_video),
        google_ready=google_meet.configured(),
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
        google_configured=google_meet.configured(),
        google_connected=bool(google_meet.saved_approval(req.db)),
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


def _week(pro, asked):
    """The Monday of the week to show, today's date for the therapist, and the first and last Mondays allowed."""
    today = timeutil.now().astimezone(timeutil.zone(pro["timezone"])).date()
    first = today - timedelta(days=today.weekday())
    last = first + timedelta(weeks=config.CALENDAR_WEEKS_AHEAD)
    try:
        monday = date.fromisoformat(asked)
        monday -= timedelta(days=monday.weekday())
    except ValueError:
        monday = first
    return min(max(monday, first), last), today, first, last


def _stretches(ticked, days):
    """Join the ticked blocks of these dates (sent as "2027-01-05T540") into unbroken stretches."""
    cells = set()
    for value in ticked:
        day, _, minute = value.partition("T")
        if day in days and minute.isdigit() and int(minute) in GRID:
            cells.add((day, int(minute)))
    stretches = []
    for day, minute in sorted(cells):
        if stretches and stretches[-1][0] == day and stretches[-1][2] == minute:
            stretches[-1] = (day, stretches[-1][1], minute + BLOCK)
        else:
            stretches.append((day, minute, minute + BLOCK))
    return stretches


def availability_form(req):
    """The therapist's calendar for one week: she ticks the blocks she is open on each date."""
    pro = scheduling.therapist(req.db)
    monday, today, first, last = _week(pro, req.query.get("week", ""))
    days = [monday + timedelta(days=n) for n in range(7)]
    open_cells = {
        (row["day"], minute)
        for row in scheduling.open_hours(req.db, days[0], days[-1])
        for minute in GRID
        if row["start_min"] <= minute and minute + BLOCK <= row["end_min"]
    }
    return req.render(
        "pro_availability.html",
        pro=pro,
        days=days,
        grid=GRID,
        open_cells=open_cells,
        today=today,
        monday=monday,
        previous=monday - timedelta(weeks=1) if monday > first else None,
        following=monday + timedelta(weeks=1) if monday < last else None,
    )


def save_availability(req):
    pro = scheduling.therapist(req.db)
    monday = _week(pro, req.form.get("week", ""))[0]
    days = [(monday + timedelta(days=n)).isoformat() for n in range(7)]
    if req.form.get("action") == "copy":
        week_before = scheduling.open_hours(req.db, monday - timedelta(days=7), monday - timedelta(days=1))
        stretches = [
            ((date.fromisoformat(row["day"]) + timedelta(days=7)).isoformat(), row["start_min"], row["end_min"])
            for row in week_before
        ]
        message = "The hours of the week before were copied into this week."
    else:
        stretches = _stretches(req.fields.get("slot", []), days)
        message = "Your hours for this week were saved."
    scheduling.set_open_hours(req.db, days, stretches)
    return req.redirect(f"/pro/availability?week={monday.isoformat()}", flash=message)


def google_connect(req):
    """Send the therapist to Google to approve this site creating Meet meetings for her."""
    if not google_meet.configured():
        raise HTTPError(404, "Google Meet has not been set up for this site yet.")
    state = secrets.token_urlsafe(24)
    response = RedirectResponse(google_meet.approval_url(state), status_code=303)
    set_cookie(response, "google_state", state, 600)
    return response


def google_callback(req):
    """Where Google sends her back. The state value proves the answer belongs to the request she started."""
    expected = req.cookies.get("google_state", "")
    returned = req.query.get("state", "")
    code = req.query.get("code", "")
    if not (expected and code and hmac.compare_digest(returned.encode(), expected.encode())):
        return req.redirect("/pro/profile", flash="Google Meet was not connected. Please try again.")
    try:
        approval = google_meet.exchange_code(code)
    except google_meet.GoogleError as error:
        log.warning("Google Meet could not be connected: %s", error)
        return req.redirect("/pro/profile", flash="Google did not complete the connection. Please try again.")
    google_meet.save_approval(req.db, approval)
    response = req.redirect("/pro/profile", flash="Google Meet is connected. Each session will get its own meeting.")
    response.delete_cookie("google_state", path="/")
    return response


def google_disconnect(req):
    google_meet.forget_approval(req.db)
    return req.redirect("/pro/profile", flash="Google Meet is disconnected. Sessions will use your fallback link.")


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

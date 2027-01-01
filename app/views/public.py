"""The public page, plus signing up and logging in."""
import sqlite3
from urllib.parse import quote

from .. import config, consent, scheduling, security, timeutil
from ..web import set_cookie

HOME_FOR_ROLE = {"customer": "/appointments", "pro": "/pro"}


def safe_next(url):
    """Only follow links back into this site after logging in."""
    if url.startswith("/") and not url.startswith("//") and "\\" not in url:
        return url
    return "/dashboard"


def _log_in(req, user_id, url):
    token = security.start_login(req.db, user_id)
    response = req.redirect(url)
    set_cookie(response, "sid", token, config.LOGIN_DAYS * 86400)
    return response


def home(req):
    """The therapist's profile and prices, and the times a client can book, in the visitor's time zone."""
    pro = scheduling.therapist(req.db)
    types = scheduling.session_types(req.db)
    offered = [row["minutes"] for row in types]
    try:
        minutes = int(req.query.get("minutes", ""))
    except ValueError:
        minutes = 0
    if minutes not in offered:
        minutes = max(offered, default=0)
    days = {}
    for start in scheduling.available_slots(req.db, pro, minutes) if pro and minutes else []:
        local = start.astimezone(req.tz)
        label = f"{local:%A} {local.day} {local:%B}"
        days.setdefault(label, []).append((timeutil.iso(start), f"{local:%H:%M}"))
    is_client = bool(req.user) and req.user["role"] == "customer"
    return req.render(
        "home.html",
        pro=pro,
        types=types,
        minutes=minutes,
        days=days,
        packages=scheduling.package_types(req.db),
        sessions_left=scheduling.sessions_left(req.db, req.user["id"]) if is_client else 0,
        needs_consent=is_client and not consent.in_force(consent.newest(req.db, req.user["id"])),
    )


def login_form(req):
    if req.user:
        return req.redirect("/dashboard")
    return req.render("login.html", next=req.query.get("next", ""))


def login(req):
    email = req.form.get("email", "").lower()
    user = req.db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    stored = user["password_hash"] if user else security.DUMMY_HASH
    if not security.verify_password(req.form.get("password", ""), stored) or not user:
        return req.render(
            "login.html",
            status=400,
            error="That email and password do not match.",
            email=email,
            next=req.form.get("next", ""),
        )
    return _log_in(req, user["id"], safe_next(req.form.get("next", "")))


def register_form(req):
    if req.user:
        return req.redirect("/dashboard")
    return req.render("register.html", next=req.query.get("next", ""))


def register(req):
    """Create a client account. The therapist's own account is not created here."""
    name = req.form.get("name", "")
    email = req.form.get("email", "").lower()
    password = req.form.get("password", "")
    error = None
    if not 1 <= len(name) <= 80:
        error = "Please enter your name."
    elif not security.EMAIL.match(email) or len(email) > 200:
        error = "Please enter a valid email address."
    elif len(password) < 8:
        error = "Please choose a password of at least 8 characters."
    if not error:
        try:
            cursor = req.db.execute(
                "INSERT INTO users (email, password_hash, name, role, timezone, created_at) "
                "VALUES (?, ?, ?, 'customer', ?, ?)",
                (email, security.hash_password(password), name, req.tzname, timeutil.iso(timeutil.now())),
            )
        except sqlite3.IntegrityError:
            error = "An account with this email already exists. Please log in instead."
    if error:
        return req.render("register.html", status=400, error=error, name=name, email=email, next=req.form.get("next", ""))
    return _log_in(req, cursor.lastrowid, safe_next(req.form.get("next", "") or "/"))


def logout(req):
    if req.token:
        security.end_login(req.db, req.token)
    response = req.redirect("/")
    response.delete_cookie("sid", path="/")
    return response


def dashboard(req):
    return req.redirect(HOME_FOR_ROLE[req.user["role"]])


def login_link(path):
    return "/login?next=" + quote(path, safe="")

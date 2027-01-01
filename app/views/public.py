"""The public page, plus signing up and logging in."""
import re
import sqlite3
from urllib.parse import quote

from .. import config, scheduling, security, timeutil
from ..web import set_cookie

EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
HOME_FOR_ROLE = {"customer": "/appointments", "pro": "/pro"}


def _safe_next(url):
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
    """The therapist's profile and the times a client can book, in the visitor's time zone."""
    pro = scheduling.therapist(req.db)
    days = {}
    for start in scheduling.available_slots(req.db, pro) if pro else []:
        local = start.astimezone(req.tz)
        label = f"{local:%A} {local.day} {local:%B}"
        days.setdefault(label, []).append((timeutil.iso(start), f"{local:%H:%M}"))
    return req.render("home.html", pro=pro, days=days)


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
    return _log_in(req, user["id"], _safe_next(req.form.get("next", "")))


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
    elif not EMAIL.match(email) or len(email) > 200:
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
    return _log_in(req, cursor.lastrowid, _safe_next(req.form.get("next", "") or "/"))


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

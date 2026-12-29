"""Pages anyone can see, plus signing up and logging in."""
import re
import sqlite3
from urllib.parse import quote

from .. import config, db, scheduling, security, timeutil
from ..web import HTTPError, set_cookie, split_list

EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
HOME_FOR_ROLE = {"customer": "/appointments", "pro": "/pro", "admin": "/admin"}


def _approved(conn):
    return conn.execute(
        "SELECT p.*, u.name FROM professionals p JOIN users u ON u.id = p.user_id "
        "WHERE p.status = 'approved' ORDER BY u.name"
    ).fetchall()


def _safe_next(url):
    """Only follow links back into this site after logging in."""
    if url.startswith("/") and not url.startswith("//") and "\\" not in url:
        return url
    return "/dashboard"


def _log_in(req, user_id, url, flash=None):
    token = security.start_login(req.db, user_id)
    response = req.redirect(url, flash=flash)
    set_cookie(response, "sid", token, config.LOGIN_DAYS * 86400)
    return response


def home(req):
    return req.render("home.html", pros=_approved(req.db)[:3])


def professionals(req):
    pros = _approved(req.db)
    language = req.query.get("language", "")
    specialty = req.query.get("specialty", "")
    languages = sorted({item for pro in pros for item in split_list(pro["languages"])})
    specialties = sorted({item for pro in pros for item in split_list(pro["specialties"])})
    if language:
        pros = [pro for pro in pros if language in split_list(pro["languages"])]
    if specialty:
        pros = [pro for pro in pros if specialty in split_list(pro["specialties"])]
    return req.render(
        "professionals.html",
        pros=pros,
        languages=languages,
        specialties=specialties,
        language=language,
        specialty=specialty,
    )


def professional(req):
    pro = scheduling.get_pro(req.db, req.params["pro_id"])
    may_preview = req.user and (req.user["role"] == "admin" or req.user["id"] == req.params["pro_id"])
    if not pro or (pro["status"] != "approved" and not may_preview):
        raise HTTPError(404, "We could not find that professional.")
    days = {}
    if pro["status"] == "approved":
        for start in scheduling.available_slots(req.db, pro):
            local = start.astimezone(req.tz)
            label = f"{local:%A} {local.day} {local:%B}"
            days.setdefault(label, []).append((timeutil.iso(start), f"{local:%H:%M}"))
    return req.render("professional.html", pro=pro, days=days)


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
    role = "pro" if req.query.get("role") == "pro" else "customer"
    return req.render("register.html", role=role, next=req.query.get("next", ""))


def register(req):
    name = req.form.get("name", "")
    email = req.form.get("email", "").lower()
    password = req.form.get("password", "")
    role = req.form.get("role", "")
    error = None
    if not 1 <= len(name) <= 80:
        error = "Please enter your name."
    elif not EMAIL.match(email) or len(email) > 200:
        error = "Please enter a valid email address."
    elif len(password) < 8:
        error = "Please choose a password of at least 8 characters."
    elif role not in ("customer", "pro"):
        error = "Please choose the kind of account you need."
    if not error:
        try:
            with db.transaction(req.db):
                cursor = req.db.execute(
                    "INSERT INTO users (email, password_hash, name, role, timezone, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (email, security.hash_password(password), name, role, req.tzname, timeutil.iso(timeutil.now())),
                )
                if role == "pro":
                    req.db.execute("INSERT INTO professionals (user_id) VALUES (?)", (cursor.lastrowid,))
        except sqlite3.IntegrityError:
            error = "An account with this email already exists. Please log in instead."
    if error:
        return req.render(
            "register.html", status=400, error=error, name=name, email=email, role=role, next=req.form.get("next", "")
        )
    if role == "pro":
        return _log_in(
            req,
            cursor.lastrowid,
            "/pro/profile",
            flash="Welcome. Complete your profile and working hours; an administrator will then review it.",
        )
    return _log_in(req, cursor.lastrowid, _safe_next(req.form.get("next", "") or "/professionals"))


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

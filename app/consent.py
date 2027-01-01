"""The online therapy consent form a client signs before booking a first session."""
from datetime import date

from . import config, scheduling, security, timeutil
from .payments import money

# Changing the wording of the form means every client signs again: give it a new version here.
VERSION = "2027-01"

# The client's details and safety information: field name, label, longest accepted answer.
FIELDS = (
    ("full_name", "Full name", 120),
    ("date_of_birth", "Date of birth", 10),
    ("email", "Email", 200),
    ("phone", "Phone number (for backups and emergencies)", 40),
    ("session_address", "Address during sessions", 300),
    ("emergency_contact", "Emergency contact (name, relationship and phone)", 300),
    ("nearest_hospital", "Nearest hospital or emergency room", 200),
)
SIGNING_AS = {"client": "Client (adult)", "guardian": "Parent / legal guardian"}


def fees_text(conn):
    """The fees as they stand now, worded for the form. A signed form keeps the wording it was signed with."""
    singles = " or ".join(
        f"{row['minutes']} minutes at {money(row['price_cents'])}" for row in scheduling.session_types(conn)
    )
    text = f"{singles} per session, paid online when you book."
    packages = ", ".join(
        f"{row['sessions']} for {money(row['price_cents'])}" for row in scheduling.package_types(conn)
    )
    if packages:
        text += f" Packages of {config.PACKAGE_MINUTES}-minute sessions are paid for in advance: {packages}."
    return text


def newest(conn, user_id):
    return conn.execute("SELECT * FROM consents WHERE user_id = ? ORDER BY id DESC LIMIT 1", (user_id,)).fetchone()


def in_force(signed):
    """Whether this signed form (a client's newest, or None) allows them to book."""
    return signed is not None and signed["version"] == VERSION


def problem(form):
    """Why a filled-in form cannot be accepted, or None if it can."""
    for name, label, limit in FIELDS:
        value = form.get(name, "")
        if not value:
            return f"Please fill in: {label}."
        if len(value) > limit:
            return f"Please shorten: {label}."
    try:
        born = date.fromisoformat(form["date_of_birth"])
    except ValueError:
        return "Please enter the date of birth as a date."
    if not date(1900, 1, 1) <= born <= timeutil.now().date():
        return "Please check the date of birth."
    if not security.EMAIL.match(form["email"]):
        return "Please enter a valid email address."
    if form.get("signing_as") not in SIGNING_AS:
        return "Please say whether you are signing as the client or as a parent or legal guardian."
    if not 0 < len(form.get("signature", "")) <= 120:
        return "Please type your full name as your signature."
    return None


def sign(conn, user_id, form):
    """Record a signed form that problem() has accepted."""
    names = [name for name, _, _ in FIELDS]
    conn.execute(
        f"INSERT INTO consents (user_id, version, {', '.join(names)}, fees, signing_as, signature, signed_at) "
        f"VALUES (?, ?, {', '.join('?' for _ in names)}, ?, ?, ?, ?)",
        (
            user_id,
            VERSION,
            *(form[name] for name in names),
            fees_text(conn),
            form["signing_as"],
            form["signature"],
            timeutil.iso(timeutil.now()),
        ),
    )

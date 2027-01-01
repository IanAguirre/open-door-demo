"""A client's pages: the consent form, booking, paying, packages and appointments."""
from urllib.parse import quote

from .. import config, consent, payments, scheduling, timeutil
from ..web import HTTPError
from .public import login_link, safe_next

CANCELLED_BY = {"customer": "customer", "pro": "therapist"}


def _own_appointment(req):
    appt = scheduling.get_appointment(req.db, req.params["appt_id"])
    if not appt or appt["customer_id"] != req.user["id"]:
        raise HTTPError(404, "We could not find that booking.")
    return appt


def _ask_for_consent(req, back):
    """Send a client who has not signed the current consent form to it; None if they have signed."""
    if consent.in_force(consent.newest(req.db, req.user["id"])):
        return None
    return req.redirect(
        "/consent?next=" + quote(back, safe=""), flash="Please complete the consent form before your first booking."
    )


def consent_form(req, error=None, status=200):
    """The form to fill in and sign, or the signed copy once that is done."""
    signed = consent.newest(req.db, req.user["id"])
    editing = bool(error) or req.query.get("edit") == "1" or not consent.in_force(signed)
    if error:
        values = req.form
    else:
        values = signed or {"full_name": req.user["name"], "email": req.user["email"]}
    return req.render(
        "consent.html",
        status=status,
        error=error,
        editing=editing,
        signed=signed,
        values=values,
        fees=consent.fees_text(req.db) if editing else signed["fees"],
        pro=scheduling.therapist(req.db),
        next=(req.form if error else req.query).get("next", ""),
    )


def save_consent(req):
    error = consent.problem(req.form)
    if error:
        return consent_form(req, error, 400)
    consent.sign(req.db, req.user["id"], req.form)
    return req.redirect(safe_next(req.form.get("next", "") or "/"), flash="Thank you. Your consent form is signed.")


def book(req):
    if not req.user:
        return req.redirect(login_link("/"), flash="Please log in or sign up to book a session.")
    if req.user["role"] != "customer":
        return req.redirect("/", flash="Only client accounts can book sessions.")
    try:
        minutes = int(req.form.get("minutes", ""))
    except ValueError:
        minutes = 0
    blocked = _ask_for_consent(req, f"/?minutes={minutes}")
    if blocked:
        return blocked
    try:
        appt_id = scheduling.book_slot(req.db, req.user["id"], minutes, req.form.get("start", ""))
    except scheduling.BookingError as error:
        return req.redirect("/", flash=str(error))
    if scheduling.get_appointment(req.db, appt_id)["package_id"]:
        left = scheduling.sessions_left(req.db, req.user["id"])
        return req.redirect(
            "/appointments", flash=f"Your session is booked from your package. Package sessions left: {left}."
        )
    return req.redirect(f"/checkout/{appt_id}")


def checkout(req):
    appt = _own_appointment(req)
    if appt["status"] != "pending_payment":
        return req.redirect("/appointments")
    return req.render("checkout.html", appt=appt, pro=scheduling.therapist(req.db))


def pay(req):
    appt = _own_appointment(req)
    try:
        payments.pay(req.db, appt)
    except payments.PaymentError as error:
        return req.redirect("/", flash=str(error))
    return req.redirect("/appointments", flash="Payment received. Your session is confirmed.")


def _package_offer(req):
    for offer in scheduling.package_types(req.db):
        if offer["sessions"] == req.params["sessions"]:
            return offer
    raise HTTPError(404, "That package is not on offer.")


def package_checkout(req):
    offer = _package_offer(req)
    return _ask_for_consent(req, req.path) or req.render(
        "package_checkout.html", offer=offer, pro=scheduling.therapist(req.db)
    )


def package_pay(req):
    blocked = _ask_for_consent(req, f"/packages/{req.params['sessions']}")
    if blocked:
        return blocked
    try:
        payments.buy_package(req.db, req.user["id"], req.params["sessions"])
    except payments.PaymentError as error:
        return req.redirect("/", flash=str(error))
    left = scheduling.sessions_left(req.db, req.user["id"])
    return req.redirect(
        f"/?minutes={config.PACKAGE_MINUTES}",
        flash=f"Payment received. You have {left} package sessions to book. Choose a time below.",
    )


def appointments(req):
    now = timeutil.now()
    mine = scheduling.appointments_for(req.db, "customer_id", req.user["id"])
    upcoming = [a for a in mine if a["status"] in ("pending_payment", "confirmed") or scheduling.room_open(a, now)]
    current = {a["id"] for a in upcoming}
    return req.render(
        "appointments.html",
        upcoming=upcoming,
        past=[a for a in reversed(mine) if a["id"] not in current],
        sessions_left=scheduling.sessions_left(req.db, req.user["id"]),
        can_join=lambda a: scheduling.room_open(a, now),
        can_cancel=lambda a: payments.cancel_problem(a, "customer", now) is None,
    )


def cancel(req):
    appt = scheduling.get_appointment(req.db, req.params["appt_id"])
    if not appt or req.user["id"] not in (appt["customer_id"], appt["pro_id"]):
        raise HTTPError(404, "We could not find that appointment.")
    try:
        refunded = payments.cancel(req.db, appt, CANCELLED_BY[req.user["role"]])
    except payments.PaymentError as error:
        return req.redirect("/dashboard", flash=str(error))
    message = "The appointment was cancelled."
    if appt["package_id"]:
        message += " The session is back in the package."
    elif refunded:
        message += " The payment has been refunded."
    return req.redirect("/dashboard", flash=message)

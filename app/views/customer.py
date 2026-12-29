"""Booking, paying and managing appointments."""
from .. import payments, scheduling, timeutil
from ..web import HTTPError
from .public import login_link

CANCEL_ROLE = {"customer": "customer", "pro": "professional", "admin": "admin"}


def _own_appointment(req):
    appt = scheduling.get_appointment(req.db, req.params["appt_id"])
    if not appt or appt["customer_id"] != req.user["id"]:
        raise HTTPError(404, "We could not find that booking.")
    return appt


def book(req):
    pro_page = f"/professionals/{req.params['pro_id']}"
    if not req.user:
        return req.redirect(login_link(pro_page), flash="Please log in or sign up to book a session.")
    if req.user["role"] != "customer":
        return req.redirect(pro_page, flash="Only customer accounts can book sessions.")
    try:
        appt_id = scheduling.book_slot(req.db, req.user["id"], req.params["pro_id"], req.form.get("start", ""))
    except scheduling.BookingError as error:
        return req.redirect(pro_page, flash=str(error))
    return req.redirect(f"/checkout/{appt_id}")


def checkout(req):
    appt = _own_appointment(req)
    if appt["status"] != "pending_payment":
        return req.redirect("/appointments")
    return req.render("checkout.html", appt=appt, pro=scheduling.get_pro(req.db, appt["pro_id"]))


def pay(req):
    appt = _own_appointment(req)
    try:
        payments.pay(req.db, appt)
    except payments.PaymentError as error:
        return req.redirect(f"/professionals/{appt['pro_id']}", flash=str(error))
    return req.redirect("/appointments", flash="Payment received. Your session is confirmed.")


def appointments(req):
    now = timeutil.now()
    mine = scheduling.appointments_for(req.db, "customer_id", req.user["id"])
    upcoming = [a for a in mine if a["status"] in ("pending_payment", "confirmed") or scheduling.room_open(a, now)]
    current = {a["id"] for a in upcoming}
    return req.render(
        "appointments.html",
        upcoming=upcoming,
        past=[a for a in reversed(mine) if a["id"] not in current],
        can_join=lambda a: scheduling.room_open(a, now),
        can_cancel=lambda a: payments.cancel_problem(a, "customer", now) is None,
    )


def cancel(req):
    appt = scheduling.get_appointment(req.db, req.params["appt_id"])
    role = req.user["role"]
    if not appt or (role != "admin" and req.user["id"] not in (appt["customer_id"], appt["pro_id"])):
        raise HTTPError(404, "We could not find that appointment.")
    try:
        refunded = payments.cancel(req.db, appt, CANCEL_ROLE[role])
    except payments.PaymentError as error:
        return req.redirect("/dashboard", flash=str(error))
    message = "The appointment was cancelled."
    if refunded:
        message += " The payment has been refunded."
    return req.redirect("/dashboard", flash=message)

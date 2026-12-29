"""Payments, refunds and what each professional is owed.

Only DemoProvider knows how money moves. To take real payments, replace it with a class
for the chosen payment company that offers the same two methods. Hosted checkout pages
work by sending the customer away and back; in that case call pay() from the page the
customer returns to, once the provider confirms the charge.
"""
import secrets
from datetime import timedelta

from . import config, db
from .timeutil import iso, now as utcnow, parse


class PaymentError(Exception):
    pass


class DemoProvider:
    """Simulated payments: no card details are collected and nothing is charged."""

    name = "demo"

    def charge(self, amount_cents, currency, description):
        return "demo_" + secrets.token_hex(8)

    def refund(self, provider_ref):
        return None


provider = DemoProvider()


def pay(conn, appt, now=None):
    """Charge for a held appointment and confirm it."""
    now = now or utcnow()
    with db.transaction(conn):
        current = conn.execute("SELECT status, hold_expires_at FROM appointments WHERE id = ?", (appt["id"],)).fetchone()
        if current["status"] != "pending_payment" or current["hold_expires_at"] < iso(now):
            raise PaymentError("This booking has expired. Please choose a time again.")
        reference = provider.charge(appt["price_cents"], config.CURRENCY, f"Session {appt['id']}")
        conn.execute(
            "INSERT INTO payments (appointment_id, amount_cents, currency, provider, provider_ref, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, 'paid', ?)",
            (appt["id"], appt["price_cents"], config.CURRENCY, provider.name, reference, iso(now)),
        )
        conn.execute("UPDATE appointments SET status = 'confirmed', hold_expires_at = NULL WHERE id = ?", (appt["id"],))


def cancel_problem(appt, by, now=None):
    """Why this person cannot cancel the appointment, or None if they can."""
    now = now or utcnow()
    if appt["status"] not in ("pending_payment", "confirmed"):
        return "This appointment can no longer be cancelled."
    starts_in = parse(appt["start_utc"]) - now
    if starts_in <= timedelta(0):
        return "This session has already started."
    if by == "customer" and appt["status"] == "confirmed" and starts_in < timedelta(hours=config.CANCEL_HOURS):
        return f"Sessions can be cancelled up to {config.CANCEL_HOURS} hours before they start."
    return None


def cancel(conn, appt, by, now=None):
    """Cancel an appointment and refund any payment. Returns True if money was refunded."""
    problem = cancel_problem(appt, by, now)
    if problem:
        raise PaymentError(problem)
    with db.transaction(conn):
        payment = conn.execute(
            "SELECT id, provider_ref FROM payments WHERE appointment_id = ? AND status = 'paid'", (appt["id"],)
        ).fetchone()
        if payment:
            provider.refund(payment["provider_ref"])
            conn.execute("UPDATE payments SET status = 'refunded' WHERE id = ?", (payment["id"],))
        conn.execute(
            "UPDATE appointments SET status = 'cancelled', cancel_reason = ? WHERE id = ?",
            (f"Cancelled by the {by}", appt["id"]),
        )
    return payment is not None


def earnings(conn, pro_id):
    """Money from completed sessions after the platform's share, split into paid out and owed."""
    row = conn.execute(
        "SELECT COALESCE(SUM(price_cents - fee_cents), 0) AS earned, "
        "COALESCE(SUM(CASE WHEN payout_id IS NULL THEN price_cents - fee_cents ELSE 0 END), 0) AS owed "
        "FROM appointments WHERE pro_id = ? AND status = 'completed'",
        (pro_id,),
    ).fetchone()
    return {"earned": row["earned"], "owed": row["owed"], "paid_out": row["earned"] - row["owed"]}


def record_payout(conn, pro_id, now=None):
    """Mark everything currently owed to a professional as paid out. Returns the amount."""
    with db.transaction(conn):
        owed = earnings(conn, pro_id)["owed"]
        if owed <= 0:
            return 0
        cursor = conn.execute(
            "INSERT INTO payouts (pro_id, amount_cents, created_at) VALUES (?, ?, ?)", (pro_id, owed, iso(now or utcnow()))
        )
        conn.execute(
            "UPDATE appointments SET payout_id = ? WHERE pro_id = ? AND status = 'completed' AND payout_id IS NULL",
            (cursor.lastrowid, pro_id),
        )
    return owed

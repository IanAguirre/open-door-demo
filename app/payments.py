"""Payments, refunds and the therapist's income.

Only DemoProvider knows how money moves. To take real payments, replace it with a class
for the chosen payment company that offers the same two methods. Hosted checkout pages
work by sending the client away and back; in that case call pay() from the page the
client returns to, once the provider confirms the charge.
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


def amount(cents):
    """A price as plain digits, with cents only when it has any: 127 or 127.50."""
    return f"{cents / 100:.{2 if cents % 100 else 0}f}"


def money(cents):
    """A price for showing to people, with cents only when it has any: $1,231 or $127.50."""
    return f"{config.CURRENCY_SYMBOL}{cents / 100:,.{2 if cents % 100 else 0}f}"


def per_session(package):
    """What one session of a package costs, in cents, rounded to the nearest whole unit of currency."""
    return round(package["price_cents"] / package["sessions"] / 100) * 100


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


def buy_package(conn, customer_id, sessions, now=None):
    """Charge for a package of prepaid sessions, which the client then books from."""
    now = now or utcnow()
    with db.transaction(conn):
        offer = conn.execute("SELECT price_cents FROM package_types WHERE sessions = ?", (sessions,)).fetchone()
        if not offer:
            raise PaymentError("That package is not on offer.")
        reference = provider.charge(offer["price_cents"], config.CURRENCY, f"Package of {sessions} sessions")
        conn.execute(
            "INSERT INTO packages (customer_id, sessions, minutes, price_cents, currency, provider, provider_ref, "
            "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                customer_id,
                sessions,
                config.PACKAGE_MINUTES,
                offer["price_cents"],
                config.CURRENCY,
                provider.name,
                reference,
                iso(now),
            ),
        )


def cancel_problem(appt, by, now=None):
    """Why this person (the 'customer' or the 'therapist') cannot cancel, or None if they can."""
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
    """Cancel an appointment and refund any payment. Returns True if money was refunded.

    A session booked from a package has no payment of its own; cancelling it frees the package session.
    """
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


def income(conn):
    """What clients have paid: for finished sessions, for sessions still to come, for packages, and refunded."""
    row = conn.execute(
        "SELECT COALESCE(SUM(CASE WHEN a.status = 'completed' AND pay.status = 'paid' THEN pay.amount_cents END), 0) AS received, "
        "COALESCE(SUM(CASE WHEN a.status = 'confirmed' AND pay.status = 'paid' THEN pay.amount_cents END), 0) AS upcoming, "
        "COALESCE(SUM(CASE WHEN pay.status = 'refunded' THEN pay.amount_cents END), 0) AS refunded "
        "FROM payments pay JOIN appointments a ON a.id = pay.appointment_id"
    ).fetchone()
    packages = conn.execute("SELECT COALESCE(SUM(price_cents), 0) FROM packages").fetchone()[0]
    return {**dict(row), "packages": packages}

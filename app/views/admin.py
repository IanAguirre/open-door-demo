"""The owner's view: review professionals, see bookings and money, record payouts."""
from .. import payments, scheduling, timeutil
from ..web import HTTPError, money


def overview(req):
    conn = req.db
    now = timeutil.now()
    pros = conn.execute(
        "SELECT p.*, u.name, u.email FROM professionals p JOIN users u ON u.id = p.user_id "
        "ORDER BY CASE p.status WHEN 'pending' THEN 0 WHEN 'approved' THEN 1 ELSE 2 END, u.name"
    ).fetchall()
    totals = conn.execute(
        "SELECT COALESCE(SUM(CASE WHEN pay.status = 'paid' THEN pay.amount_cents END), 0) AS collected, "
        "COALESCE(SUM(CASE WHEN pay.status = 'refunded' THEN pay.amount_cents END), 0) AS refunded, "
        "COALESCE(SUM(CASE WHEN a.status = 'completed' THEN a.fee_cents END), 0) AS fees "
        "FROM payments pay JOIN appointments a ON a.id = pay.appointment_id"
    ).fetchone()
    owed = {pro["user_id"]: payments.earnings(conn, pro["user_id"])["owed"] for pro in pros}
    appts = conn.execute(
        scheduling.APPOINTMENT_SQL + " WHERE pay.id IS NOT NULL ORDER BY a.start_utc DESC LIMIT 50"
    ).fetchall()
    return req.render(
        "admin.html",
        pros=pros,
        totals=totals,
        owed=owed,
        owed_total=sum(owed.values()),
        appts=appts,
        can_cancel=lambda a: payments.cancel_problem(a, "admin", now) is None,
    )


def set_status(req):
    status = req.form.get("status", "")
    pro = scheduling.get_pro(req.db, req.params["pro_id"])
    if not pro or status not in ("approved", "suspended"):
        raise HTTPError(404, "We could not find that professional.")
    req.db.execute("UPDATE professionals SET status = ? WHERE user_id = ?", (status, pro["user_id"]))
    return req.redirect("/admin", flash=f"{pro['name']} is now {status}.")


def payout(req):
    pro = scheduling.get_pro(req.db, req.params["pro_id"])
    if not pro:
        raise HTTPError(404, "We could not find that professional.")
    amount = payments.record_payout(req.db, pro["user_id"])
    if not amount:
        return req.redirect("/admin", flash=f"Nothing is owed to {pro['name']}.")
    return req.redirect("/admin", flash=f"Recorded a payout of {money(amount)} to {pro['name']}.")

import asyncio
import json
import tempfile
import unittest
from datetime import datetime, timedelta
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from app import db, payments, scheduling, security, timeutil
from app.main import create_app
from app.timeutil import UTC, iso
from app.web import money


class Client:
    """A minimal browser: sends requests straight to the app and keeps cookies."""

    def __init__(self, app):
        self.app, self.cookies = app, {}

    def request(self, method, url, form=None, data=None, csrf=True):
        parts = urlsplit(url)
        headers, body = [(b"host", b"testserver")], b""
        token = self.cookies.get("csrf", "") if csrf else "wrong"
        if form is not None:
            body = urlencode({**form, "csrf": token}).encode()
            headers.append((b"content-type", b"application/x-www-form-urlencoded"))
        elif data is not None:
            body = json.dumps(data).encode()
            headers += [(b"content-type", b"application/json"), (b"x-csrf-token", token.encode())]
        if self.cookies:
            headers.append((b"cookie", "; ".join(f"{k}={v}" for k, v in self.cookies.items()).encode()))
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": method,
            "scheme": "http",
            "path": parts.path,
            "raw_path": parts.path.encode(),
            "query_string": parts.query.encode(),
            "root_path": "",
            "headers": headers,
            "client": ("127.0.0.1", 50000),
            "server": ("testserver", 80),
        }
        inbound = [{"type": "http.request", "body": body, "more_body": False}]
        sent = []

        async def receive():
            return inbound.pop(0) if inbound else {"type": "http.disconnect"}

        async def send(message):
            sent.append(message)

        asyncio.run(self.app(scope, receive, send))
        start = next(m for m in sent if m["type"] == "http.response.start")
        response = type("Response", (), {})()
        response.status = start["status"]
        response.text = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body").decode()
        response.location = ""
        for name, value in start["headers"]:
            if name == b"location":
                response.location = value.decode()
            elif name == b"set-cookie":
                for key, morsel in SimpleCookie(value.decode()).items():
                    if morsel["max-age"] == "0":
                        self.cookies.pop(key, None)
                    else:
                        self.cookies[key] = morsel.coded_value
        return response

    def get(self, url):
        return self.request("GET", url)

    def post(self, url, form=None, **kwargs):
        return self.request("POST", url, form=form or {}, **kwargs)


class AppTestCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "test.db"
        self.app = create_app(self.path, demo_data=False)
        self.conn = db.connect(self.path)
        self.addCleanup(self.conn.close)
        self.password_hash = security.hash_password("secret-pass")

    def add_user(self, email, role, zone="UTC"):
        cursor = self.conn.execute(
            "INSERT INTO users (email, password_hash, name, role, timezone, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (email, self.password_hash, email.split("@")[0], role, zone, iso(timeutil.now())),
        )
        return cursor.lastrowid

    def add_pro(self, email="pro@test.org", zone="UTC", minutes=60, status="approved", hours=None):
        """A professional charging 50.00, open every day all day unless hours are given."""
        pro_id = self.add_user(email, "pro", zone)
        self.conn.execute(
            "INSERT INTO professionals (user_id, price_cents, session_minutes, status) VALUES (?, 5000, ?, ?)",
            (pro_id, minutes, status),
        )
        rows = hours if hours is not None else [(day, 0, 24 * 60) for day in range(7)]
        self.conn.executemany(
            "INSERT INTO availability (pro_id, weekday, start_min, end_min) VALUES (?, ?, ?, ?)",
            [(pro_id, day, start, end) for day, start, end in rows],
        )
        return pro_id

    def login(self, email):
        client = Client(self.app)
        client.get("/login")
        response = client.post("/login", {"email": email, "password": "secret-pass"})
        self.assertEqual(response.status, 303)
        return client

    def book_and_pay(self, client, pro_id, hours_ahead=30):
        """Book the first open time at least this far ahead; returns the appointment id."""
        pro = scheduling.get_pro(self.conn, pro_id)
        cutoff = timeutil.now() + timedelta(hours=hours_ahead)
        start = next(slot for slot in scheduling.available_slots(self.conn, pro) if slot >= cutoff)
        response = client.post(f"/professionals/{pro_id}/book", {"start": iso(start)})
        self.assertEqual(response.status, 303)
        self.assertIn("/checkout/", response.location)
        appt_id = int(response.location.rsplit("/", 1)[1])
        self.assertEqual(client.post(f"/checkout/{appt_id}/pay").status, 303)
        return appt_id

    def appointment(self, appt_id):
        return scheduling.get_appointment(self.conn, appt_id)


class SchedulingTests(AppTestCase):
    def test_slots_are_built_in_the_professionals_time_zone(self):
        # Dubai is always 4 hours ahead of UTC: Monday 09:00 and 10:00 there are 05:00 and 06:00 UTC.
        pro_id = self.add_pro(zone="Asia/Dubai", hours=[(0, 9 * 60, 11 * 60)])
        sunday = datetime(2026, 1, 4, tzinfo=UTC)
        slots = scheduling.available_slots(self.conn, scheduling.get_pro(self.conn, pro_id), sunday)
        self.assertEqual(
            [iso(slot) for slot in slots],
            ["2026-01-05T05:00:00Z", "2026-01-05T06:00:00Z", "2026-01-12T05:00:00Z", "2026-01-12T06:00:00Z"],
        )

    def test_times_skipped_by_a_clock_change_are_not_offered(self):
        # In Madrid on 29 March 2026 the clock jumps from 02:00 to 03:00.
        pro_id = self.add_pro(zone="Europe/Madrid", minutes=30, hours=[(6, 2 * 60, 4 * 60)])
        now = datetime(2026, 3, 27, tzinfo=UTC)
        slots = scheduling.available_slots(self.conn, scheduling.get_pro(self.conn, pro_id), now)
        on_the_day = [iso(slot) for slot in slots if slot.date() == datetime(2026, 3, 29).date()]
        self.assertEqual(on_the_day, ["2026-03-29T01:00:00Z", "2026-03-29T01:30:00Z"])

    def test_a_time_can_only_be_booked_once_and_too_soon_is_refused(self):
        pro_id = self.add_pro()
        first, second = self.add_user("a@test.org", "customer"), self.add_user("b@test.org", "customer")
        now = datetime(2026, 1, 4, 12, tzinfo=UTC)
        pro = scheduling.get_pro(self.conn, pro_id)
        slot = scheduling.available_slots(self.conn, pro, now)[0]
        self.assertEqual(slot, now + timedelta(hours=2))
        scheduling.book_slot(self.conn, first, pro_id, iso(slot), now)
        self.assertNotIn(slot, scheduling.available_slots(self.conn, pro, now))
        with self.assertRaises(scheduling.BookingError):
            scheduling.book_slot(self.conn, second, pro_id, iso(slot), now)
        with self.assertRaises(scheduling.BookingError):
            scheduling.book_slot(self.conn, second, pro_id, iso(now + timedelta(hours=1)), now)

    def test_an_unpaid_hold_expires_and_frees_the_time(self):
        pro_id = self.add_pro()
        customer = self.add_user("a@test.org", "customer")
        now = datetime(2026, 1, 4, 12, tzinfo=UTC)
        pro = scheduling.get_pro(self.conn, pro_id)
        slot = scheduling.available_slots(self.conn, pro, now)[5]
        appt_id = scheduling.book_slot(self.conn, customer, pro_id, iso(slot), now)
        later = now + timedelta(minutes=11)
        scheduling.settle(self.conn, later)
        self.assertEqual(self.appointment(appt_id)["status"], "cancelled")
        self.assertIn(slot, scheduling.available_slots(self.conn, pro, later))
        with self.assertRaises(payments.PaymentError):
            payments.pay(self.conn, self.appointment(appt_id), later)


class WebTests(AppTestCase):
    def test_a_form_without_the_right_token_is_rejected(self):
        client = Client(self.app)
        client.get("/login")
        response = client.post("/login", {"email": "x@test.org", "password": "secret-pass"}, csrf=False)
        self.assertEqual(response.status, 403)

    def test_sign_up_book_pay_then_cancel_for_a_refund(self):
        pro_id = self.add_pro()
        client = Client(self.app)
        client.get("/register")
        signup = {"name": "Ana", "email": "ana@test.org", "password": "long-enough", "role": "customer"}
        self.assertEqual(client.post("/register", signup).status, 303)

        appt_id = self.book_and_pay(client, pro_id)
        appt = self.appointment(appt_id)
        self.assertEqual((appt["status"], appt["payment_status"]), ("confirmed", "paid"))
        self.assertEqual((appt["price_cents"], appt["fee_cents"]), (5000, 1000))
        self.assertIn("Confirmed", client.get("/appointments").text)

        self.assertEqual(client.post(f"/appointments/{appt_id}/cancel").status, 303)
        appt = self.appointment(appt_id)
        self.assertEqual((appt["status"], appt["payment_status"]), ("cancelled", "refunded"))
        pro = scheduling.get_pro(self.conn, pro_id)
        self.assertIn(timeutil.parse(appt["start_utc"]), scheduling.available_slots(self.conn, pro))

    def test_a_customer_cannot_cancel_close_to_the_start_but_the_professional_can(self):
        pro_id = self.add_pro()
        self.add_user("ana@test.org", "customer")
        customer, pro = self.login("ana@test.org"), self.login("pro@test.org")
        appt_id = self.book_and_pay(customer, pro_id, hours_ahead=3)
        customer.post(f"/appointments/{appt_id}/cancel")
        self.assertEqual(self.appointment(appt_id)["status"], "confirmed")
        pro.post(f"/appointments/{appt_id}/cancel")
        appt = self.appointment(appt_id)
        self.assertEqual((appt["status"], appt["payment_status"]), ("cancelled", "refunded"))

    def test_unapproved_professionals_are_hidden_and_cannot_be_booked(self):
        pro_id = self.add_pro(status="pending")
        self.add_user("ana@test.org", "customer")
        client = self.login("ana@test.org")
        self.assertEqual(client.get(f"/professionals/{pro_id}").status, 404)
        start = iso(timeutil.now().replace(minute=0, second=0) + timedelta(hours=30))
        client.post(f"/professionals/{pro_id}/book", {"start": start})
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM appointments").fetchone()[0], 0)

    def test_pages_are_limited_to_the_right_kind_of_account(self):
        self.add_user("ana@test.org", "customer")
        self.assertEqual(Client(self.app).get("/admin").status, 303)
        client = self.login("ana@test.org")
        self.assertEqual(client.get("/admin").status, 403)
        self.assertEqual(client.get("/pro").status, 403)

    def test_the_session_room_is_private_and_passes_messages_between_the_two_people(self):
        pro_id = self.add_pro()
        self.add_user("ana@test.org", "customer")
        self.add_user("eve@test.org", "customer")
        customer, pro, outsider = self.login("ana@test.org"), self.login("pro@test.org"), self.login("eve@test.org")
        appt_id = self.book_and_pay(customer, pro_id)
        started = timeutil.now() - timedelta(minutes=5)
        self.conn.execute(
            "UPDATE appointments SET start_utc = ?, end_utc = ? WHERE id = ?",
            (iso(started), iso(started + timedelta(hours=1)), appt_id),
        )
        room = f"/session/{appt_id}"

        self.assertEqual(customer.get(room).status, 200)
        self.assertEqual(outsider.get(room).status, 404)
        self.assertEqual(outsider.get(room + "/events").status, 404)
        self.assertEqual(outsider.request("POST", room + "/events", data={"kind": "chat", "body": "hi"}).status, 404)

        sent = customer.request("POST", room + "/events", data={"kind": "chat", "body": "Hello <b>there</b>"})
        self.assertEqual(sent.status, 200)
        customer.request("POST", room + "/events", data={"kind": "signal", "body": {"type": "ready"}})
        self.assertEqual(customer.request("POST", room + "/events", data={"kind": "chat", "body": "  "}).status, 400)

        events = json.loads(pro.get(room + "/events?after=0").text)["events"]
        self.assertEqual([(e["kind"], e["body"]) for e in events], [("chat", "Hello <b>there</b>"), ("signal", {"type": "ready"})])
        self.assertEqual(json.loads(pro.get(f"{room}/events?after={events[-1]['id']}").text)["events"], [])
        self.assertEqual(json.loads(customer.get(room + "/events?after=0").text)["events"], [])
        self.assertIn("Hello &lt;b&gt;there&lt;/b&gt;", pro.get(room).text)

    def test_completed_sessions_are_owed_to_the_professional_until_paid_out(self):
        pro_id = self.add_pro()
        self.add_user("ana@test.org", "customer")
        self.add_user("boss@test.org", "admin")
        customer, pro, admin = self.login("ana@test.org"), self.login("pro@test.org"), self.login("boss@test.org")
        appt_id = self.book_and_pay(customer, pro_id)
        self.assertEqual(payments.earnings(self.conn, pro_id)["owed"], 0)

        past = timeutil.now() - timedelta(days=1)
        self.conn.execute(
            "UPDATE appointments SET start_utc = ?, end_utc = ? WHERE id = ?",
            (iso(past), iso(past + timedelta(hours=1)), appt_id),
        )
        self.assertIn(money(4000), pro.get("/pro/earnings").text)
        self.assertEqual(self.appointment(appt_id)["status"], "completed")
        self.assertEqual(payments.earnings(self.conn, pro_id), {"earned": 4000, "owed": 4000, "paid_out": 0})

        self.assertEqual(admin.post(f"/admin/payouts/{pro_id}").status, 303)
        self.assertEqual(payments.earnings(self.conn, pro_id), {"earned": 4000, "owed": 0, "paid_out": 4000})
        self.assertEqual(payments.record_payout(self.conn, pro_id), 0)


if __name__ == "__main__":
    unittest.main()

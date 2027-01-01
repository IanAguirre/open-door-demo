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

MEETING = "https://meet.example.org/my-room"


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

    def add_therapist(self, zone="UTC", minutes=60, meeting_url=MEETING, hours=None):
        """The site's therapist, charging 50.00, open every day all day unless hours are given."""
        pro_id = self.add_user("pro@test.org", "pro", zone)
        self.conn.execute(
            "INSERT INTO professionals (user_id, price_cents, session_minutes, meeting_url) VALUES (?, 5000, ?, ?)",
            (pro_id, minutes, meeting_url),
        )
        rows = hours if hours is not None else [(day, 0, 24 * 60) for day in range(7)]
        self.conn.executemany(
            "INSERT INTO availability (pro_id, weekday, start_min, end_min) VALUES (?, ?, ?, ?)",
            [(pro_id, day, start, end) for day, start, end in rows],
        )
        return scheduling.therapist(self.conn)

    def login(self, email):
        client = Client(self.app)
        client.get("/login")
        response = client.post("/login", {"email": email, "password": "secret-pass"})
        self.assertEqual(response.status, 303)
        return client

    def book_and_pay(self, client, hours_ahead=30):
        """Book the first open time at least this far ahead; returns the appointment id."""
        cutoff = timeutil.now() + timedelta(hours=hours_ahead)
        pro = scheduling.therapist(self.conn)
        start = next(slot for slot in scheduling.available_slots(self.conn, pro) if slot >= cutoff)
        response = client.post("/book", {"start": iso(start)})
        self.assertEqual(response.status, 303)
        self.assertIn("/checkout/", response.location)
        appt_id = int(response.location.rsplit("/", 1)[1])
        self.assertEqual(client.post(f"/checkout/{appt_id}/pay").status, 303)
        return appt_id

    def appointment(self, appt_id):
        return scheduling.get_appointment(self.conn, appt_id)

    def move_to(self, appt_id, start):
        self.conn.execute(
            "UPDATE appointments SET start_utc = ?, end_utc = ? WHERE id = ?",
            (iso(start), iso(start + timedelta(hours=1)), appt_id),
        )


class SchedulingTests(AppTestCase):
    def test_slots_are_built_in_the_therapists_time_zone(self):
        # Johannesburg is always 2 hours ahead of UTC: Monday 09:00 and 10:00 there are 07:00 and 08:00 UTC.
        pro = self.add_therapist(zone="Africa/Johannesburg", hours=[(0, 9 * 60, 11 * 60)])
        sunday = datetime(2026, 1, 4, tzinfo=UTC)
        self.assertEqual(
            [iso(slot) for slot in scheduling.available_slots(self.conn, pro, sunday)],
            ["2026-01-05T07:00:00Z", "2026-01-05T08:00:00Z", "2026-01-12T07:00:00Z", "2026-01-12T08:00:00Z"],
        )

    def test_times_skipped_by_a_clock_change_are_not_offered(self):
        # In Madrid on 29 March 2026 the clock jumps from 02:00 to 03:00.
        pro = self.add_therapist(zone="Europe/Madrid", minutes=30, hours=[(6, 2 * 60, 4 * 60)])
        slots = scheduling.available_slots(self.conn, pro, datetime(2026, 3, 27, tzinfo=UTC))
        on_the_day = [iso(slot) for slot in slots if slot.date() == datetime(2026, 3, 29).date()]
        self.assertEqual(on_the_day, ["2026-03-29T01:00:00Z", "2026-03-29T01:30:00Z"])

    def test_a_time_can_only_be_booked_once_and_too_soon_is_refused(self):
        pro = self.add_therapist()
        first, second = self.add_user("a@test.org", "customer"), self.add_user("b@test.org", "customer")
        now = datetime(2026, 1, 4, 12, tzinfo=UTC)
        slot = scheduling.available_slots(self.conn, pro, now)[0]
        self.assertEqual(slot, now + timedelta(hours=2))
        scheduling.book_slot(self.conn, first, iso(slot), now)
        self.assertNotIn(slot, scheduling.available_slots(self.conn, pro, now))
        with self.assertRaises(scheduling.BookingError):
            scheduling.book_slot(self.conn, second, iso(slot), now)
        with self.assertRaises(scheduling.BookingError):
            scheduling.book_slot(self.conn, second, iso(now + timedelta(hours=1)), now)

    def test_an_unpaid_hold_expires_and_frees_the_time(self):
        pro = self.add_therapist()
        customer = self.add_user("a@test.org", "customer")
        now = datetime(2026, 1, 4, 12, tzinfo=UTC)
        slot = scheduling.available_slots(self.conn, pro, now)[5]
        appt_id = scheduling.book_slot(self.conn, customer, iso(slot), now)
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
        pro = self.add_therapist()
        client = Client(self.app)
        self.assertIn('name="start"', client.get("/").text)
        signup = {"name": "Ana", "email": "ana@test.org", "password": "long-enough"}
        self.assertEqual(client.post("/register", signup).status, 303)

        appt_id = self.book_and_pay(client)
        appt = self.appointment(appt_id)
        self.assertEqual((appt["status"], appt["payment_status"], appt["price_cents"]), ("confirmed", "paid", 5000))
        self.assertIn("Confirmed", client.get("/appointments").text)

        self.assertEqual(client.post(f"/appointments/{appt_id}/cancel").status, 303)
        appt = self.appointment(appt_id)
        self.assertEqual((appt["status"], appt["payment_status"]), ("cancelled", "refunded"))
        self.assertIn(timeutil.parse(appt["start_utc"]), scheduling.available_slots(self.conn, pro))

    def test_a_client_cannot_cancel_close_to_the_start_but_the_therapist_can(self):
        self.add_therapist()
        self.add_user("ana@test.org", "customer")
        client, therapist = self.login("ana@test.org"), self.login("pro@test.org")
        appt_id = self.book_and_pay(client, hours_ahead=3)
        client.post(f"/appointments/{appt_id}/cancel")
        self.assertEqual(self.appointment(appt_id)["status"], "confirmed")
        therapist.post(f"/appointments/{appt_id}/cancel")
        appt = self.appointment(appt_id)
        self.assertEqual((appt["status"], appt["payment_status"]), ("cancelled", "refunded"))

    def test_pages_are_limited_to_the_right_kind_of_account(self):
        self.add_therapist()
        self.add_user("ana@test.org", "customer")
        self.assertEqual(Client(self.app).get("/pro").status, 303)
        self.assertEqual(self.login("ana@test.org").get("/pro").status, 403)
        therapist = self.login("pro@test.org")
        self.assertEqual(therapist.get("/appointments").status, 403)
        start = iso(timeutil.now().replace(minute=0, second=0) + timedelta(hours=30))
        therapist.post("/book", {"start": start})
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM appointments").fetchone()[0], 0)

    def test_the_session_page_gives_only_the_two_people_the_video_link_and_chat(self):
        self.add_therapist()
        self.add_user("ana@test.org", "customer")
        self.add_user("eve@test.org", "customer")
        client, therapist, outsider = self.login("ana@test.org"), self.login("pro@test.org"), self.login("eve@test.org")
        appt_id = self.book_and_pay(client)
        self.move_to(appt_id, timeutil.now() - timedelta(minutes=5))
        room = f"/session/{appt_id}"

        self.assertIn(f'href="{MEETING}"', client.get(room).text)
        self.assertIn(f'href="{MEETING}"', therapist.get(room).text)
        self.assertNotIn(MEETING, outsider.get("/").text + outsider.get("/appointments").text)
        self.assertEqual(outsider.get(room).status, 404)
        self.assertEqual(outsider.get(room + "/events").status, 404)
        self.assertEqual(outsider.request("POST", room + "/events", data={"body": "hi"}).status, 404)

        self.assertEqual(client.request("POST", room + "/events", data={"body": "Hello <b>there</b>"}).status, 200)
        self.assertEqual(client.request("POST", room + "/events", data={"body": "  "}).status, 400)
        events = json.loads(therapist.get(room + "/events?after=0").text)["events"]
        self.assertEqual([e["body"] for e in events], ["Hello <b>there</b>"])
        self.assertEqual(json.loads(therapist.get(f"{room}/events?after={events[-1]['id']}").text)["events"], [])
        self.assertEqual(json.loads(client.get(room + "/events?after=0").text)["events"], [])
        self.assertIn("Hello &lt;b&gt;there&lt;/b&gt;", therapist.get(room).text)

    def test_the_video_link_must_be_a_full_https_address(self):
        self.add_therapist(meeting_url="")
        therapist = self.login("pro@test.org")
        profile = {"name": "Dr Test", "price": "75.50", "session_minutes": "50", "timezone": "Africa/Johannesburg"}
        for bad in ("zoom.us/j/123", "http://zoom.us/j/123", "javascript:alert(1)"):
            self.assertEqual(therapist.post("/pro/profile", {**profile, "meeting_url": bad}).status, 400)
        self.assertEqual(scheduling.therapist(self.conn)["meeting_url"], "")
        self.assertEqual(therapist.post("/pro/profile", {**profile, "meeting_url": "https://zoom.us/j/123"}).status, 303)
        saved = scheduling.therapist(self.conn)
        self.assertEqual((saved["meeting_url"], saved["price_cents"]), ("https://zoom.us/j/123", 7550))

    def test_income_follows_sessions_from_paid_to_finished_or_refunded(self):
        self.add_therapist()
        self.add_user("ana@test.org", "customer")
        client, therapist = self.login("ana@test.org"), self.login("pro@test.org")
        finished, refunded = self.book_and_pay(client), self.book_and_pay(client, hours_ahead=40)
        self.assertEqual(payments.income(self.conn), {"received": 0, "upcoming": 10000, "refunded": 0})

        self.move_to(finished, timeutil.now() - timedelta(days=1))
        therapist.post(f"/appointments/{refunded}/cancel")
        self.assertIn(money(5000), therapist.get("/pro/income").text)
        self.assertEqual(self.appointment(finished)["status"], "completed")
        self.assertEqual(payments.income(self.conn), {"received": 5000, "upcoming": 0, "refunded": 5000})


if __name__ == "__main__":
    unittest.main()

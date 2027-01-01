import asyncio
import io
import json
import tempfile
import unittest
from datetime import date, datetime, timedelta
from http.cookies import SimpleCookie
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlencode, urlsplit

from app import config, consent, db, google_meet, payments, scheduling, security, timeutil
from app.main import create_app
from app.timeutil import UTC, iso
from app.web import money

MEETING = "https://meet.example.org/my-room"
JAN_4_AND_5 = [("2026-01-04", 0, 24 * 60), ("2026-01-05", 0, 24 * 60)]
SIGNED = {
    "full_name": "Ana Test",
    "date_of_birth": "1990-05-17",
    "email": "ana@test.org",
    "phone": "+965 5550 0100",
    "session_address": "12 Example Street, Kuwait City",
    "emergency_contact": "Sam Test, brother, +965 5550 0101",
    "nearest_hospital": "Example Hospital",
    "signing_as": "client",
    "signature": "Ana Test",
}


def date_of(text):
    return date.fromisoformat(text)


class Client:
    """A minimal browser: sends requests straight to the app and keeps cookies."""

    def __init__(self, app):
        self.app, self.cookies = app, {}

    def request(self, method, url, form=None, data=None, csrf=True):
        parts = urlsplit(url)
        headers, body = [(b"host", b"testserver")], b""
        token = self.cookies.get("csrf", "") if csrf else "wrong"
        if form is not None:
            body = urlencode({**form, "csrf": token}, doseq=True).encode()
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

    def add_client(self, email):
        """A client who has already signed the consent form."""
        user_id = self.add_user(email, "customer")
        consent.sign(self.conn, user_id, SIGNED)
        return user_id

    def add_therapist(self, zone="UTC", prices=None, packages=None, meeting_url=MEETING, hours=None):
        """The site's therapist, offering 60-minute sessions at 50.00, open all day for the coming weeks, unless told otherwise."""
        pro_id = self.add_user("pro@test.org", "pro", zone)
        self.conn.execute("INSERT INTO professionals (user_id, meeting_url) VALUES (?, ?)", (pro_id, meeting_url))
        self.conn.executemany(
            "INSERT INTO session_types (minutes, price_cents) VALUES (?, ?)", (prices or {60: 5000}).items()
        )
        self.conn.executemany(
            "INSERT INTO package_types (sessions, price_cents) VALUES (?, ?)", (packages or {}).items()
        )
        if hours is None:
            today = timeutil.now().date()
            hours = [((today + timedelta(days=n)).isoformat(), 0, 24 * 60) for n in range(-1, 21)]
        scheduling.set_open_hours(self.conn, [], hours)
        return scheduling.therapist(self.conn)

    def login(self, email):
        client = Client(self.app)
        client.get("/login")
        response = client.post("/login", {"email": email, "password": "secret-pass"})
        self.assertEqual(response.status, 303)
        return client

    def book(self, client, minutes=60, hours_ahead=30):
        """Ask for the first open time at least this far ahead; returns the response."""
        cutoff = timeutil.now() + timedelta(hours=hours_ahead)
        pro = scheduling.therapist(self.conn)
        start = next(slot for slot in scheduling.available_slots(self.conn, pro, minutes) if slot >= cutoff)
        return client.post("/book", {"start": iso(start), "minutes": str(minutes)})

    def book_and_pay(self, client, minutes=60, hours_ahead=30):
        """Book and pay for a single session; returns the appointment id."""
        response = self.book(client, minutes, hours_ahead)
        self.assertEqual(response.status, 303)
        self.assertIn("/checkout/", response.location)
        appt_id = int(response.location.rsplit("/", 1)[1])
        self.assertEqual(client.post(f"/checkout/{appt_id}/pay").status, 303)
        return appt_id

    def appointment(self, appt_id):
        return scheduling.get_appointment(self.conn, appt_id)

    def appointments(self):
        rows = self.conn.execute("SELECT id FROM appointments ORDER BY id").fetchall()
        return [self.appointment(row["id"]) for row in rows]

    def move_to(self, appt_id, start):
        self.conn.execute(
            "UPDATE appointments SET start_utc = ?, end_utc = ? WHERE id = ?",
            (iso(start), iso(start + timedelta(hours=1)), appt_id),
        )


class SchedulingTests(AppTestCase):
    def test_slots_are_built_in_the_therapists_time_zone(self):
        # Johannesburg is always 2 hours ahead of UTC: 09:00 and 10:00 there are 07:00 and 08:00 UTC.
        pro = self.add_therapist(zone="Africa/Johannesburg", hours=[("2026-01-05", 9 * 60, 11 * 60)])
        sunday = datetime(2026, 1, 4, tzinfo=UTC)
        self.assertEqual(
            [iso(slot) for slot in scheduling.available_slots(self.conn, pro, 60, sunday)],
            ["2026-01-05T07:00:00Z", "2026-01-05T08:00:00Z"],
        )

    def test_times_skipped_by_a_clock_change_are_not_offered(self):
        # In Madrid on 29 March 2026 the clock jumps from 02:00 to 03:00, so only the 03:00 block exists.
        pro = self.add_therapist(zone="Europe/Madrid", hours=[("2026-03-29", 2 * 60, 4 * 60)])
        slots = scheduling.available_slots(self.conn, pro, 50, datetime(2026, 3, 27, tzinfo=UTC))
        on_the_day = [iso(slot) for slot in slots if slot.date() == datetime(2026, 3, 29).date()]
        self.assertEqual(on_the_day, ["2026-03-29T01:00:00Z"])

    def test_a_time_can_only_be_booked_once_and_too_soon_is_refused(self):
        pro = self.add_therapist(hours=JAN_4_AND_5)
        first, second = self.add_user("a@test.org", "customer"), self.add_user("b@test.org", "customer")
        now = datetime(2026, 1, 4, 12, tzinfo=UTC)
        slot = scheduling.available_slots(self.conn, pro, 60, now)[0]
        self.assertEqual(slot, now + timedelta(hours=2))
        scheduling.book_slot(self.conn, first, 60, iso(slot), now)
        self.assertNotIn(slot, scheduling.available_slots(self.conn, pro, 60, now))
        with self.assertRaises(scheduling.BookingError):
            scheduling.book_slot(self.conn, second, 60, iso(slot), now)
        with self.assertRaises(scheduling.BookingError):
            scheduling.book_slot(self.conn, second, 60, iso(now + timedelta(hours=1)), now)

    def test_an_unpaid_hold_expires_and_frees_the_time(self):
        pro = self.add_therapist(hours=JAN_4_AND_5)
        customer = self.add_user("a@test.org", "customer")
        now = datetime(2026, 1, 4, 12, tzinfo=UTC)
        slot = scheduling.available_slots(self.conn, pro, 60, now)[5]
        appt_id = scheduling.book_slot(self.conn, customer, 60, iso(slot), now)
        later = now + timedelta(minutes=11)
        scheduling.settle(self.conn, later)
        self.assertEqual(self.appointment(appt_id)["status"], "cancelled")
        self.assertIn(slot, scheduling.available_slots(self.conn, pro, 60, later))
        with self.assertRaises(payments.PaymentError):
            payments.pay(self.conn, self.appointment(appt_id), later)

    def test_each_session_length_has_its_own_price_and_other_lengths_are_refused(self):
        pro = self.add_therapist(prices={25: 12700, 50: 24700}, hours=JAN_4_AND_5)
        customer = self.add_user("a@test.org", "customer")
        now = datetime(2026, 1, 4, 12, tzinfo=UTC)
        # 14:00 is the first hour that is at least two hours away; either length can start there.
        start = datetime(2026, 1, 4, 14, tzinfo=UTC)
        self.assertIn(start, scheduling.available_slots(self.conn, pro, 50, now))
        appt = self.appointment(scheduling.book_slot(self.conn, customer, 25, iso(start), now))
        self.assertEqual((appt["price_cents"], appt["end_utc"]), (12700, iso(start + timedelta(minutes=25))))
        self.assertNotIn(start, scheduling.available_slots(self.conn, pro, 50, now))
        with self.assertRaises(scheduling.BookingError):
            scheduling.book_slot(self.conn, customer, 40, iso(now + timedelta(hours=5)), now)


class MoneyTests(unittest.TestCase):
    def test_prices_show_cents_only_when_they_have_any(self):
        self.assertEqual([money(123100), money(12750), money(0)], ["$1,231", "$127.50", "$0"])
        # 1,231 for 6 sessions is 205.17 each and 2,312 for 12 is 192.67: shown to the nearest whole dollar.
        self.assertEqual(payments.per_session({"price_cents": 123100, "sessions": 6}), 20500)
        self.assertEqual(payments.per_session({"price_cents": 231200, "sessions": 12}), 19300)


class WebTests(AppTestCase):
    def test_a_form_without_the_right_token_is_rejected(self):
        client = Client(self.app)
        client.get("/login")
        response = client.post("/login", {"email": "x@test.org", "password": "secret-pass"}, csrf=False)
        self.assertEqual(response.status, 403)

    def test_a_new_client_must_sign_the_consent_form_before_booking(self):
        self.add_therapist()
        client = Client(self.app)
        self.assertIn('name="start"', client.get("/").text)
        signup = {"name": "Ana", "email": "ana@test.org", "password": "long-enough"}
        self.assertEqual(client.post("/register", signup).status, 303)

        self.assertTrue(self.book(client).location.startswith("/consent"))
        unsigned = {**SIGNED, "signature": ""}
        self.assertEqual(client.post("/consent", unsigned).status, 400)
        self.assertTrue(self.book(client).location.startswith("/consent"))
        self.assertEqual(self.appointments(), [])

        self.assertEqual(client.post("/consent", {**SIGNED, "next": "/?minutes=60"}).location, "/?minutes=60")
        page = client.get("/consent").text
        self.assertIn("Signed by Ana Test", page)
        self.assertIn("60 minutes at $50 per session", page)
        self.book_and_pay(client)

    def test_book_pay_then_cancel_for_a_refund(self):
        pro = self.add_therapist()
        self.add_client("ana@test.org")
        client = self.login("ana@test.org")
        appt_id = self.book_and_pay(client)
        appt = self.appointment(appt_id)
        self.assertEqual((appt["status"], appt["payment_status"], appt["price_cents"]), ("confirmed", "paid", 5000))
        self.assertIn("Confirmed", client.get("/appointments").text)

        self.assertEqual(client.post(f"/appointments/{appt_id}/cancel").status, 303)
        appt = self.appointment(appt_id)
        self.assertEqual((appt["status"], appt["payment_status"]), ("cancelled", "refunded"))
        self.assertIn(timeutil.parse(appt["start_utc"]), scheduling.available_slots(self.conn, pro, 60))

    def test_a_client_cannot_cancel_close_to_the_start_but_the_therapist_can(self):
        self.add_therapist()
        self.add_client("ana@test.org")
        client, therapist = self.login("ana@test.org"), self.login("pro@test.org")
        appt_id = self.book_and_pay(client, hours_ahead=3)
        client.post(f"/appointments/{appt_id}/cancel")
        self.assertEqual(self.appointment(appt_id)["status"], "confirmed")
        therapist.post(f"/appointments/{appt_id}/cancel")
        appt = self.appointment(appt_id)
        self.assertEqual((appt["status"], appt["payment_status"]), ("cancelled", "refunded"))

    def test_package_sessions_are_booked_without_paying_until_the_package_is_used_up(self):
        self.add_therapist(prices={25: 12700, 50: 24700}, packages={3: 69300})
        self.add_client("ana@test.org")
        client, therapist = self.login("ana@test.org"), self.login("pro@test.org")
        ana = self.conn.execute("SELECT id FROM users WHERE email = 'ana@test.org'").fetchone()["id"]
        self.assertEqual(client.get("/packages/6").status, 404)
        self.assertIn("About $231 per session", client.get("/").text)
        self.assertEqual(client.post("/packages/3/pay").status, 303)
        self.assertEqual(scheduling.sessions_left(self.conn, ana), 3)

        self.assertEqual(self.book(client, 50).location, "/appointments")
        first = self.appointments()[0]
        self.assertEqual((first["status"], first["payment_status"], first["price_cents"]), ("confirmed", "package", 0))
        self.assertIn("/checkout/", self.book(client, 25, hours_ahead=40).location)
        self.assertEqual(scheduling.sessions_left(self.conn, ana), 2)

        # Cancelled in time, the session goes back; cancelled by nobody, it is used.
        client.post(f"/appointments/{first['id']}/cancel")
        self.assertEqual(scheduling.sessions_left(self.conn, ana), 3)
        for hours_ahead in (50, 60, 70):
            self.assertEqual(self.book(client, 50, hours_ahead).location, "/appointments")
        self.assertEqual(scheduling.sessions_left(self.conn, ana), 0)
        self.assertIn("/checkout/", self.book(client, 50, hours_ahead=80).location)

        self.assertEqual(payments.income(self.conn)["packages"], 69300)
        self.assertIn("Package session", therapist.get("/pro").text)
        self.assertIn(money(69300), therapist.get("/pro/income").text)

    def test_pages_are_limited_to_the_right_kind_of_account(self):
        self.add_therapist()
        ana = self.add_client("ana@test.org")
        self.add_client("eve@test.org")
        self.assertEqual(Client(self.app).get("/pro").status, 303)
        self.assertEqual(self.login("ana@test.org").get("/pro").status, 403)
        therapist = self.login("pro@test.org")
        self.assertEqual(therapist.get("/appointments").status, 403)
        self.assertEqual(self.book(therapist).status, 303)
        self.assertEqual(self.appointments(), [])

        # A client's safety details are for the therapist only.
        details = therapist.get(f"/pro/clients/{ana}/consent")
        self.assertIn("Sam Test, brother, +965 5550 0101", details.text)
        self.assertNotIn("Update my details", details.text)
        self.assertEqual(self.login("eve@test.org").get(f"/pro/clients/{ana}/consent").status, 403)

    def test_the_session_page_gives_only_the_two_people_the_video_link_and_chat(self):
        self.add_therapist()
        self.add_client("ana@test.org")
        self.add_client("eve@test.org")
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

    def test_the_profile_refuses_bad_prices_and_video_links(self):
        self.add_therapist(meeting_url="")
        therapist = self.login("pro@test.org")
        profile = {"name": "Dr Test", "price_50": "247", "timezone": "Africa/Johannesburg"}
        for bad in ("zoom.us/j/123", "http://zoom.us/j/123", "javascript:alert(1)"):
            self.assertEqual(therapist.post("/pro/profile", {**profile, "meeting_url": bad}).status, 400)
        self.assertEqual(therapist.post("/pro/profile", {**profile, "price_50": "free"}).status, 400)
        self.assertEqual(therapist.post("/pro/profile", {**profile, "price_50": "", "package_3": "693"}).status, 400)
        saved = scheduling.therapist(self.conn)
        self.assertEqual((saved["meeting_url"], saved["name"]), ("", "pro"))

        good = {**profile, "price_25": "127.50", "package_3": "693", "meeting_url": "https://zoom.us/j/123"}
        self.assertEqual(therapist.post("/pro/profile", good).status, 303)
        self.assertEqual(scheduling.therapist(self.conn)["meeting_url"], "https://zoom.us/j/123")
        self.assertEqual([tuple(row) for row in scheduling.session_types(self.conn)], [(25, 12750), (50, 24700)])
        self.assertEqual([tuple(row) for row in scheduling.package_types(self.conn)], [(3, 69300)])

    def test_the_calendar_saves_one_weeks_ticked_hours_and_can_copy_the_week_before(self):
        pro = self.add_therapist(hours=[])
        therapist = self.login("pro@test.org")
        today = timeutil.now().date()
        monday = today + timedelta(days=7 - today.weekday())
        tuesday, last_month = monday + timedelta(days=1), monday - timedelta(days=30)
        # The last three are not accepted: a date outside the week, a half hour, and a time before the calendar starts.
        ticked = [f"{monday}T540", f"{monday}T600", f"{monday}T720", f"{tuesday}T600"]
        ticked += [f"{last_month}T600", f"{monday}T690", f"{monday}T60"]
        saved = therapist.post("/pro/availability", {"week": str(monday), "action": "save", "slot": ticked})
        marked = [(str(monday), 540, 660), (str(monday), 720, 780), (str(tuesday), 600, 660)]
        far = monday + timedelta(days=13)
        self.assertEqual([tuple(row) for row in scheduling.open_hours(self.conn, last_month, far)], marked)
        calendar = therapist.get(saved.location).text
        self.assertRegex(calendar, rf'value="{monday}T600"[^>]*checked')
        self.assertNotRegex(calendar, rf'value="{monday}T660"[^>]*checked')

        # Each marked hour is one session starting on the hour, so 50-minute sessions are not run back to back.
        offered = [iso(slot) for slot in scheduling.available_slots(self.conn, pro, 50)]
        times = [f"{monday}T09:00:00Z", f"{monday}T10:00:00Z", f"{monday}T12:00:00Z", f"{tuesday}T10:00:00Z"]
        self.assertEqual(offered, times)

        therapist.post("/pro/availability", {"week": str(monday + timedelta(days=7)), "action": "copy"})
        copied = [((date_of(day) + timedelta(days=7)).isoformat(), start, end) for day, start, end in marked]
        self.assertEqual([tuple(row) for row in scheduling.open_hours(self.conn, last_month, far)], marked + copied)

    def test_google_meet_is_approved_once_and_then_each_session_gets_its_own_meeting(self):
        self.add_therapist()
        self.add_client("ana@test.org")
        client, therapist = self.login("ana@test.org"), self.login("pro@test.org")
        first, second, third = (self.book_and_pay(client, hours_ahead=hours) for hours in (30, 40, 50))
        created = []

        def google(request, timeout=None):
            if request.full_url == google_meet.TOKEN_URL:
                return io.BytesIO(json.dumps({"access_token": "access-1", "refresh_token": "refresh-1"}).encode())
            created.append(request.get_header("Authorization"))
            return io.BytesIO(json.dumps({"meetingUri": f"https://meet.google.com/room-{len(created)}"}).encode())

        registered = mock.patch.multiple(config, GOOGLE_CLIENT_ID="id-1", GOOGLE_CLIENT_SECRET="secret-1")
        with registered, mock.patch("urllib.request.urlopen", side_effect=google):
            state = parse_qs(urlsplit(therapist.get("/pro/google/connect").location).query)["state"][0]
            # An answer that does not carry the value she was sent to Google with is refused.
            therapist.get("/pro/google/callback?code=abc&state=someone-elses")
            self.assertIsNone(google_meet.saved_approval(self.conn))
            therapist.get(f"/pro/google/callback?code=abc&state={state}")
            self.assertEqual(google_meet.saved_approval(self.conn), "refresh-1")

            self.assertIn('href="https://meet.google.com/room-1"', client.get(f"/session/{first}").text)
            self.assertIn('href="https://meet.google.com/room-1"', therapist.get(f"/session/{first}").text)
            self.assertIn('href="https://meet.google.com/room-2"', client.get(f"/session/{second}").text)
            self.assertEqual(created, ["Bearer access-1", "Bearer access-1"])

        # When Google cannot be reached, the session falls back to the link in her profile.
        with registered, mock.patch("urllib.request.urlopen", side_effect=OSError("down")):
            with self.assertLogs("app.google_meet", "WARNING"):
                self.assertIn(f'href="{MEETING}"', client.get(f"/session/{third}").text)

    def test_income_follows_sessions_from_paid_to_finished_or_refunded(self):
        self.add_therapist()
        self.add_client("ana@test.org")
        client, therapist = self.login("ana@test.org"), self.login("pro@test.org")
        finished, refunded = self.book_and_pay(client), self.book_and_pay(client, hours_ahead=40)
        self.assertEqual(payments.income(self.conn), {"received": 0, "upcoming": 10000, "refunded": 0, "packages": 0})

        self.move_to(finished, timeutil.now() - timedelta(days=1))
        therapist.post(f"/appointments/{refunded}/cancel")
        self.assertIn(money(5000), therapist.get("/pro/income").text)
        self.assertEqual(self.appointment(finished)["status"], "completed")
        self.assertEqual(payments.income(self.conn), {"received": 5000, "upcoming": 0, "refunded": 5000, "packages": 0})


if __name__ == "__main__":
    unittest.main()

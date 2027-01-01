"""All settings for the site. Change values here; nothing else needs editing.

A few are read from the web host's environment when the site is online (see render.yaml);
on your own PC the value after the comma is used.
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# Brand (change the name here and it changes everywhere)
APP_NAME = "Realign Thinking"
TAGLINE = "Private online therapy sessions, wherever you are"

# Demo mode shows the demo logins, simulates payments and opens session pages early.
DEMO_MODE = True
# The password for the demo logins. One set by the web host is kept off the login page.
DEMO_PASSWORD = os.environ.get("DEMO_PASSWORD") or "demo1234"
SHOW_DEMO_PASSWORD = not os.environ.get("DEMO_PASSWORD")

HOST = os.environ.get("APP_HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8000"))
DB_PATH = BASE_DIR / "data" / "app.db"
# The site's own address, as people type it. Render supplies its address by itself.
SITE_URL = os.environ.get("SITE_URL") or os.environ.get("RENDER_EXTERNAL_URL") or f"http://{HOST}:{PORT}"
COOKIE_SECURE = os.environ.get("COOKIE_SECURE") == "1"  # must be on once the site is served over HTTPS
LOGIN_DAYS = 14
# The practice's contact address, shown to signed-in clients on the consent form.
# It comes from the web host so that it is not published with the code.
CONTACT_EMAIL = os.environ.get("CONTACT_EMAIL", "")

# Money
CURRENCY = "USD"
CURRENCY_SYMBOL = "$"
PACKAGE_MINUTES = 50  # packages are sold for sessions of this length

# Booking rules
BOOKING_DAYS_AHEAD = 14
MIN_NOTICE_MINUTES = 120  # earliest bookable time from now
HOLD_MINUTES = 10  # how long a chosen time is held while the client pays
CANCEL_HOURS = 24  # clients can cancel for a refund up to this long before the start

# Session page (video link and chat)
ROOM_OPENS_MINUTES_BEFORE = 10
ROOM_GRACE_MINUTES = 10  # stays open this long after the scheduled end
# Each session gets its own Google Meet, created on the therapist's Google account once she
# has approved that on her profile page. These two values identify the site to Google; they
# come from a project in Google's developer console (see README.md) and are set on the web host.
GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET", "")
# The link used when a Google Meet cannot be created. She can change it on her profile page;
# this is only the starting value for a new site.
MEETING_URL = os.environ.get("MEETING_URL", "")

# The therapist's calendar shows these hours of the day, in blocks of this many minutes.
# Each block she marks open holds one session, which starts at the start of the block.
CALENDAR_FIRST_HOUR = 6
CALENDAR_LAST_HOUR = 22
CALENDAR_BLOCK_MINUTES = 60
CALENDAR_WEEKS_AHEAD = 8

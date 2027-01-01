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
# Video sessions take place in the therapist's own room on a video meeting service.
# She pastes its link into her profile. This is only the starting value for a new site.
MEETING_URL = os.environ.get("MEETING_URL", "")

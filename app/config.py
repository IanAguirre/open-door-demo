"""All settings for the site. Change values here; nothing else needs editing.

A few are read from the web host's environment when the site is online (see render.yaml);
on your own PC the value after the comma is used.
"""
import json
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# Brand (placeholder name: change it here and it changes everywhere)
APP_NAME = "Open Door"
TAGLINE = "Talk to a professional who speaks your language"

# Demo mode shows the demo logins, simulates payments and opens session rooms early.
DEMO_MODE = True
# The password for the three demo logins. One set by the web host is kept off the login page.
DEMO_PASSWORD = os.environ.get("DEMO_PASSWORD") or "demo1234"
SHOW_DEMO_PASSWORD = not os.environ.get("DEMO_PASSWORD")

HOST = os.environ.get("APP_HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8000"))
DB_PATH = BASE_DIR / "data" / "app.db"
COOKIE_SECURE = os.environ.get("COOKIE_SECURE") == "1"  # must be on once the site is served over HTTPS
LOGIN_DAYS = 14

# Money
CURRENCY = "USD"
CURRENCY_SYMBOL = "$"
COMMISSION_PERCENT = 20  # share of each session kept by the platform

# Booking rules
BOOKING_DAYS_AHEAD = 14
MIN_NOTICE_MINUTES = 120  # earliest bookable time from now
HOLD_MINUTES = 10  # how long a chosen time is held while the customer pays
CANCEL_HOURS = 24  # customers can cancel for a refund up to this long before the start

# Session room
ROOM_OPENS_MINUTES_BEFORE = 10
ROOM_GRACE_MINUTES = 10  # room stays open this long after the scheduled end
# Video calls connect directly between the two browsers. An empty list contacts no
# outside service and works on one network. For calls across the internet the browsers
# need STUN/TURN servers to find each other, e.g. [{"urls": "stun:stun.example.org:3478"}].
ICE_SERVERS = json.loads(os.environ.get("ICE_SERVERS") or "[]")

"""Times are stored as UTC text and converted to a person's time zone only for display."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, available_timezones

UTC = timezone.utc
FORMAT = "%Y-%m-%dT%H:%M:%SZ"
TIMEZONES = sorted(available_timezones())
_KNOWN = set(TIMEZONES)


def now():
    return datetime.now(UTC).replace(microsecond=0)


def iso(moment):
    return moment.astimezone(UTC).strftime(FORMAT)


def parse(text):
    return datetime.strptime(text, FORMAT).replace(tzinfo=UTC)


def is_zone(name):
    return name in _KNOWN


def zone(name):
    return ZoneInfo(name if name in _KNOWN else "UTC")

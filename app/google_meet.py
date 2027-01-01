"""Google Meet meetings for sessions, created on the therapist's own Google account.

She approves this once on her profile page. Google then gives the site a long-lived key
(a "refresh token") that is kept in the settings table and allows one thing only: creating
Meet meetings for her, and seeing the ones this site created.
"""
import json
import logging
import urllib.error
import urllib.parse
import urllib.request

from . import config

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
SPACES_URL = "https://meet.googleapis.com/v2/spaces"
SCOPE = "https://www.googleapis.com/auth/meetings.space.created"
TOKEN_SETTING = "google_refresh_token"
log = logging.getLogger(__name__)


class GoogleError(Exception):
    pass


def configured():
    """Whether the site has been registered with Google (see README.md)."""
    return bool(config.GOOGLE_CLIENT_ID and config.GOOGLE_CLIENT_SECRET)


def redirect_uri():
    return config.SITE_URL.rstrip("/") + "/pro/google/callback"


def approval_url(state):
    """Where to send the therapist so that she can approve the site on Google's own pages."""
    return AUTH_URL + "?" + urllib.parse.urlencode(
        {
            "client_id": config.GOOGLE_CLIENT_ID,
            "redirect_uri": redirect_uri(),
            "response_type": "code",
            "scope": SCOPE,
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
        }
    )


def _ask_google(url, form=None, body=None, access_token=None):
    if form is not None:
        data, content_type = urllib.parse.urlencode(form).encode(), "application/x-www-form-urlencoded"
    else:
        data, content_type = json.dumps(body).encode(), "application/json"
    request = urllib.request.Request(url, data=data, headers={"Content-Type": content_type})
    if access_token:
        request.add_header("Authorization", f"Bearer {access_token}")
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        raise GoogleError(f"Google answered {error.code}: {error.read(300).decode('utf-8', 'replace')}") from None
    except (OSError, ValueError) as error:
        raise GoogleError(f"Google could not be reached: {error}") from None


def exchange_code(code):
    """Turn the one-time code Google sends back after approval into the long-lived key."""
    answer = _ask_google(
        TOKEN_URL,
        form={
            "code": code,
            "client_id": config.GOOGLE_CLIENT_ID,
            "client_secret": config.GOOGLE_CLIENT_SECRET,
            "redirect_uri": redirect_uri(),
            "grant_type": "authorization_code",
        },
    )
    if not answer.get("refresh_token"):
        raise GoogleError("Google did not return a long-lived key.")
    return answer["refresh_token"]


def create_meeting(refresh_token):
    """Create a new Meet on the therapist's account and return its link."""
    access_token = _ask_google(
        TOKEN_URL,
        form={
            "refresh_token": refresh_token,
            "client_id": config.GOOGLE_CLIENT_ID,
            "client_secret": config.GOOGLE_CLIENT_SECRET,
            "grant_type": "refresh_token",
        },
    ).get("access_token")
    if not access_token:
        raise GoogleError("Google did not accept the stored approval.")
    # TRUSTED: anyone outside the therapist's own account has to ask to join, and she lets them in.
    space = _ask_google(SPACES_URL, body={"config": {"accessType": "TRUSTED"}}, access_token=access_token)
    link = space.get("meetingUri", "")
    if not link.startswith("https://"):
        raise GoogleError("Google did not return a meeting link.")
    return link


def saved_approval(conn):
    row = conn.execute("SELECT value FROM settings WHERE name = ?", (TOKEN_SETTING,)).fetchone()
    return row["value"] if row else None


def save_approval(conn, refresh_token):
    conn.execute("INSERT OR REPLACE INTO settings (name, value) VALUES (?, ?)", (TOKEN_SETTING, refresh_token))


def forget_approval(conn):
    conn.execute("DELETE FROM settings WHERE name = ?", (TOKEN_SETTING,))


def link_for(conn, appt):
    """The Google Meet for this appointment, created the first time it is asked for; None if there is none."""
    if appt["meeting_url"]:
        return appt["meeting_url"]
    approval = saved_approval(conn)
    if not (approval and configured()):
        return None
    try:
        link = create_meeting(approval)
    except GoogleError as error:
        log.warning("Could not create a Google Meet for appointment %s: %s", appt["id"], error)
        return None
    # If both people opened the page at the same moment, the first link saved is the one both get.
    conn.execute("UPDATE appointments SET meeting_url = ? WHERE id = ? AND meeting_url = ''", (link, appt["id"]))
    return conn.execute("SELECT meeting_url FROM appointments WHERE id = ?", (appt["id"],)).fetchone()["meeting_url"]

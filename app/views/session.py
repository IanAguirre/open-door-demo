"""The session page: the link to the video meeting, and chat between the two people."""
from urllib.parse import urlsplit

from starlette.responses import JSONResponse

from .. import config, google_meet, scheduling, timeutil
from ..web import HTTPError

MAX_CHAT = 2000


def _appointment(req):
    appt = scheduling.get_appointment(req.db, req.params["appt_id"])
    if not appt or req.user["id"] not in (appt["customer_id"], appt["pro_id"]):
        raise HTTPError(404, "We could not find that session.")
    return appt


def _open_appointment(req):
    appt = _appointment(req)
    if not scheduling.room_open(appt):
        raise HTTPError(409, "This session has ended.")
    return appt


def room(req):
    appt = _appointment(req)
    if not scheduling.room_open(appt):
        if appt["status"] == "confirmed":
            message = f"The session page opens {config.ROOM_OPENS_MINUTES_BEFORE} minutes before the start time."
        else:
            message = "This session has ended."
        return req.redirect("/dashboard", flash=message)
    chat = req.db.execute(
        "SELECT id, sender_id, body, created_at FROM messages WHERE appointment_id = ? ORDER BY id", (appt["id"],)
    ).fetchall()
    is_pro = req.user["id"] == appt["pro_id"]
    # This session's own Google Meet if one can be made, otherwise the link from the therapist's profile.
    meeting_url = google_meet.link_for(req.db, appt) or scheduling.therapist(req.db)["meeting_url"]
    return req.render(
        "session.html",
        appt=appt,
        chat=chat,
        last_id=chat[-1]["id"] if chat else 0,
        is_pro=is_pro,
        other_name=appt["customer_name"] if is_pro else appt["pro_name"],
        meeting_url=meeting_url,
        meeting_host=urlsplit(meeting_url).hostname,
        google_ready=google_meet.configured(),
    )


def events(req):
    """Chat lines the other person has sent since the given message id."""
    appt = _open_appointment(req)
    try:
        after = int(req.query.get("after", "0"))
    except ValueError:
        after = 0
    rows = req.db.execute(
        "SELECT id, body, created_at FROM messages WHERE appointment_id = ? AND id > ? AND sender_id != ? ORDER BY id",
        (appt["id"], after, req.user["id"]),
    ).fetchall()
    return JSONResponse(
        {"events": [{"id": row["id"], "body": row["body"], "at": req.fmt_time(row["created_at"])} for row in rows]}
    )


def send(req):
    appt = _open_appointment(req)
    body = req.json.get("body") if isinstance(req.json, dict) else None
    if not isinstance(body, str) or not 0 < len(body.strip()) <= MAX_CHAT:
        raise HTTPError(400, "That message could not be sent.")
    stamp = timeutil.iso(timeutil.now())
    cursor = req.db.execute(
        "INSERT INTO messages (appointment_id, sender_id, body, created_at) VALUES (?, ?, ?, ?)",
        (appt["id"], req.user["id"], body.strip(), stamp),
    )
    return JSONResponse({"id": cursor.lastrowid, "at": req.fmt_time(stamp)})

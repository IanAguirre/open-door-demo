"""The private session room: video call set-up messages and chat between the two people."""
import json
from datetime import timedelta

from starlette.responses import JSONResponse

from .. import config, scheduling, timeutil
from ..web import HTTPError

MAX_CHAT = 2000
MAX_SIGNAL = 20000


def _appointment(req):
    appt = scheduling.get_appointment(req.db, req.params["appt_id"])
    if not appt or req.user["id"] not in (appt["customer_id"], appt["pro_id"]):
        raise HTTPError(404, "We could not find that session.")
    return appt


def _open_appointment(req):
    appt = _appointment(req)
    if not scheduling.room_open(appt):
        raise HTTPError(409, "This session room is closed.")
    return appt


def room(req):
    appt = _appointment(req)
    if not scheduling.room_open(appt):
        if appt["status"] == "confirmed":
            message = f"The session room opens {config.ROOM_OPENS_MINUTES_BEFORE} minutes before the start time."
        else:
            message = "This session has ended."
        return req.redirect("/dashboard", flash=message)
    chat = req.db.execute(
        "SELECT sender_id, body, created_at FROM messages WHERE appointment_id = ? AND kind = 'chat' ORDER BY id",
        (appt["id"],),
    ).fetchall()
    last_id = req.db.execute(
        "SELECT COALESCE(MAX(id), 0) FROM messages WHERE appointment_id = ?", (appt["id"],)
    ).fetchone()[0]
    is_pro = req.user["id"] == appt["pro_id"]
    return req.render(
        "session.html",
        appt=appt,
        chat=chat,
        last_id=last_id,
        is_pro=is_pro,
        other_name=appt["customer_name"] if is_pro else appt["pro_name"],
        ice=json.dumps(config.ICE_SERVERS),
    )


def events(req):
    """Everything the other person has sent since the given message id."""
    appt = _open_appointment(req)
    try:
        after = int(req.query.get("after", "0"))
    except ValueError:
        after = 0
    rows = req.db.execute(
        "SELECT id, kind, body, created_at FROM messages "
        "WHERE appointment_id = ? AND id > ? AND sender_id != ? ORDER BY id",
        (appt["id"], after, req.user["id"]),
    ).fetchall()
    return JSONResponse(
        {
            "events": [
                {
                    "id": row["id"],
                    "kind": row["kind"],
                    "body": json.loads(row["body"]) if row["kind"] == "signal" else row["body"],
                    "at": req.fmt_time(row["created_at"]),
                }
                for row in rows
            ]
        }
    )


def send(req):
    appt = _open_appointment(req)
    data = req.json if isinstance(req.json, dict) else {}
    kind, body = data.get("kind"), data.get("body")
    if kind == "chat" and isinstance(body, str) and 0 < len(body.strip()) <= MAX_CHAT:
        text = body.strip()
    elif kind == "signal" and isinstance(body, dict) and len(json.dumps(body)) <= MAX_SIGNAL:
        text = json.dumps(body)
    else:
        raise HTTPError(400, "That message could not be sent.")
    now = timeutil.now()
    cursor = req.db.execute(
        "INSERT INTO messages (appointment_id, sender_id, kind, body, created_at) VALUES (?, ?, ?, ?, ?)",
        (appt["id"], req.user["id"], kind, text, timeutil.iso(now)),
    )
    # Call set-up messages are only useful for a few seconds, so old ones are not kept.
    req.db.execute(
        "DELETE FROM messages WHERE appointment_id = ? AND kind = 'signal' AND created_at < ?",
        (appt["id"], timeutil.iso(now - timedelta(minutes=5))),
    )
    return JSONResponse({"id": cursor.lastrowid, "at": req.fmt_time(timeutil.iso(now))})

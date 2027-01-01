"""What every page shares: who is logged in, form protection, templates and time zones."""
import hmac
import json
import secrets
from urllib.parse import parse_qs, quote, unquote

import jinja2
from starlette.concurrency import run_in_threadpool
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from . import config, consent, db, scheduling, security, seed, timeutil
from .payments import amount, money, per_session

MAX_BODY = 64 * 1024
CONTENT_POLICY = (
    "default-src 'self'; img-src 'self' data:; media-src 'self' blob:; object-src 'none'; "
    "base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
)
STATUS_LABELS = {
    "pending_payment": "Awaiting payment",
    "confirmed": "Confirmed",
    "completed": "Completed",
    "cancelled": "Cancelled",
}


class HTTPError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


def split_list(text):
    return [item.strip() for item in text.split(",") if item.strip()]


def initials(name):
    return "".join(part[0] for part in name.split()[:2]).upper()


templates = jinja2.Environment(
    loader=jinja2.FileSystemLoader(str(config.BASE_DIR / "app" / "templates")), autoescape=True
)
templates.filters.update(money=money, amount=amount, per_session=per_session, tags=split_list, initials=initials)
templates.globals.update(
    config=config,
    status_labels=STATUS_LABELS,
    demo_logins=seed.DEMO_LOGINS,
    consent_fields=consent.FIELDS,
    signing_as=consent.SIGNING_AS,
)


def set_cookie(response, name, value, max_age):
    response.set_cookie(
        name, value, max_age=max_age, path="/", httponly=True, samesite="lax", secure=config.COOKIE_SECURE
    )


class Req:
    """One incoming request, with the logged-in user and an open database connection."""

    def __init__(self, request, body, conn):
        self.method = request.method
        self.path = request.url.path
        self.query = request.query_params
        self.params = request.path_params
        self.cookies = request.cookies
        self.headers = request.headers
        self.db = conn
        # form has one value per field; fields has every value, for boxes that can be ticked many times.
        self.form, self.fields, self.json = {}, {}, None
        if body:
            if request.headers.get("content-type", "").startswith("application/json"):
                try:
                    self.json = json.loads(body)
                except ValueError:
                    pass
            else:
                self.fields = parse_qs(body.decode("utf-8", "replace"), keep_blank_values=True)
                self.form = {key: values[-1].strip() for key, values in self.fields.items()}
        self.wants_json = self.path.endswith("/events")
        self.token = self.cookies.get("sid", "")
        self.user = security.find_user(conn, self.token) if self.token else None
        self.csrf = self.cookies.get("csrf") or secrets.token_urlsafe(24)
        # Times are shown in the visitor's own time zone, reported by their browser.
        browser_zone = unquote(self.cookies.get("tz", ""))
        if timeutil.is_zone(browser_zone):
            self.tzname = browser_zone
        else:
            self.tzname = self.user["timezone"] if self.user else "UTC"
        self.tz = timeutil.zone(self.tzname)

    def csrf_ok(self):
        sent = self.form.get("csrf") or self.headers.get("x-csrf-token", "")
        expected = self.cookies.get("csrf", "")
        return bool(expected) and hmac.compare_digest(sent.encode(), expected.encode())

    def fmt_datetime(self, stamp):
        local = timeutil.parse(stamp).astimezone(self.tz)
        return f"{local:%a} {local.day} {local:%b %Y}, {local:%H:%M}"

    def fmt_time(self, stamp):
        return f"{timeutil.parse(stamp).astimezone(self.tz):%H:%M}"

    def render(self, template, status=200, **context):
        flash = unquote(self.cookies.get("flash", ""))
        html = templates.get_template(template).render(
            user=self.user,
            csrf=self.csrf,
            flash=flash,
            tzname=self.tzname,
            # A page fetched before the browser reported its time zone is drawn again once.
            redraw_for_zone=self.method == "GET",
            dt=self.fmt_datetime,
            tm=self.fmt_time,
            **context,
        )
        response = HTMLResponse(html, status_code=status)
        if flash:
            response.delete_cookie("flash", path="/")
        return response

    def redirect(self, url, flash=None):
        response = RedirectResponse(url, status_code=303)
        if flash:
            set_cookie(response, "flash", quote(flash), 60)
        return response

    def error(self, status, message):
        if self.wants_json:
            return JSONResponse({"error": message}, status_code=status)
        return self.render("error.html", status=status, message=message)

    def finish(self, response):
        if self.cookies.get("csrf") != self.csrf:
            set_cookie(response, "csrf", self.csrf, 30 * 86400)
        response.headers["Content-Security-Policy"] = CONTENT_POLICY
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Cache-Control"] = "no-store"
        if config.DEMO_MODE:
            # Keep a demo with made-up people out of search engines.
            response.headers["X-Robots-Tag"] = "noindex, nofollow"
        return response


def _run(view, roles, req):
    if req.method == "POST" and not req.csrf_ok():
        raise HTTPError(403, "This form has expired. Please go back, refresh the page and try again.")
    scheduling.settle(req.db)
    if roles:
        if not req.user:
            if req.wants_json:
                raise HTTPError(401, "Please log in again.")
            return req.redirect("/login?next=" + quote(req.path, safe=""))
        if req.user["role"] not in roles:
            raise HTTPError(403, "This page is not available for your account.")
    return view(req)


def _handle(view, roles, request, body):
    conn = db.connect(request.app.state.db_path)
    try:
        req = Req(request, body, conn)
        try:
            response = _run(view, roles, req)
        except HTTPError as error:
            response = req.error(error.status, error.message)
        return req.finish(response)
    finally:
        conn.close()


def page(view, roles=None):
    """Turn a plain function taking a Req into a web endpoint, optionally limited to some roles."""

    async def endpoint(request):
        body = b""
        if request.method == "POST":
            async for chunk in request.stream():
                body += chunk
                if len(body) > MAX_BODY:
                    return Response("Request too large", status_code=413)
        return await run_in_threadpool(_handle, view, roles, request, body)

    return endpoint


async def not_found(request, exc):
    html = templates.get_template("error.html").render(
        user=None, csrf="", flash="", tzname="UTC", status=404, message="We could not find that page."
    )
    return HTMLResponse(html, status_code=404)

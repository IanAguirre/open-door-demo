# Open Door

A small booking site for one therapist. A client sees her profile and open times, books one,
pays to confirm it, and joins the session by video. It runs in any phone or computer browser;
there is no app to install.

"Open Door" is a placeholder name. Change `APP_NAME` in [app/config.py](app/config.py).

## Start it on this PC

Double-click `start.bat`, or run:

```
python run.py --open
```

The site opens at http://127.0.0.1:8000. Close the window (or press Ctrl+C) to stop it.

Demo logins, both with the password `demo1234`:

| Role      | Email                  |
|-----------|------------------------|
| Client    | `customer@example.com` |
| Therapist | `pro@example.com`      |

The therapist profile comes from her published university profile. The price, working hours and
the sample client are placeholders; they are set in [app/seed.py](app/seed.py). To start again
with fresh sample data, stop the site and delete the `data` folder.

## What it does

**Clients**
- See the therapist's profile and her open times, shown in the client's own time zone.
- Pick a time and pay to confirm it. The time is held for 10 minutes while they pay.
- Open the session page to join the video call and to chat with the therapist.
- Cancel for a refund up to 24 hours before the start.

**The therapist**
- Edits her profile, price, session length, time zone and video meeting link.
- Sets weekly working hours. Open times are worked out from these.
- Sees upcoming and past appointments, opens session pages, cancels and refunds.
- Sees income: received for past sessions, paid for upcoming ones, and refunded.

## How video works

Video sessions take place in the therapist's own room on a video meeting service. She pastes
that room's link into her profile. Only clients with a paid session see it, on their session
page, from 10 minutes before the start (in demo mode, at any time before the session ends).

The site itself carries no video. A built-in video call was tried first and removed, because it
could not connect two devices reliably without a relay service. The code for it is in the first
version on GitHub if it is wanted later; it would also need a relay (a "TURN" service).

Choose a meeting service that has a waiting room, so the therapist lets each client in herself
and a link kept by a former client is of no use on its own.

## Put the demo online (Render)

[render.yaml](render.yaml) holds the settings for a free Render web service.

1. Put `app`, `tests`, `README.md`, `requirements.txt`, `run.py` and `render.yaml` in a GitHub
   repository. Leave out the Word document and the `data` folder.
2. In Render, press **New**, then **Blueprint**, and choose the repository. If Render cannot see
   it, make the repository public and paste its address instead.
3. Render asks for `DEMO_PASSWORD` (the password for the two demo logins, kept off the login
   page) and `MEETING_URL` (the therapist's video meeting link; may be left empty).
4. Press **Deploy Blueprint**. Render shows the address, ending in `.onrender.com`.

To publish a later version, upload the changed files to GitHub, then press **Manual Deploy** on
the Render service page.

**What to expect on the free plan**

- The site sleeps after 15 minutes without visitors. The next visit takes about a minute.
- All data is wiped whenever it sleeps or restarts, and the sample data is rebuilt. Profile
  changes made on the site are lost then; lasting ones go in [app/seed.py](app/seed.py).
- Anyone who has the address can sign up. The site asks search engines not to list it.

## What is simulated, and what a real launch needs

This is a working demo, not a finished service.

- **Payments are simulated.** No card details are collected and no money moves. A real payment
  company is connected in [app/payments.py](app/payments.py). It has to be one that serves
  businesses in the therapist's own country.
- **Data does not last on the free host.** Real use needs a host that keeps the database.
- **The therapist's account comes from the sample data.** A real launch needs a proper way to
  create it and to reset passwords.
- **No emails.** There are no confirmation or reminder emails.
- **Chat messages are stored as plain text** in the database file.
- **Privacy and professional rules.** Therapy involves health information. Before real clients
  use it, it has to meet the privacy law and professional rules that apply to the therapist and
  to her clients' countries.
- **Security settings for going live.** Turn off `DEMO_MODE`, remove the demo logins, serve the
  site over HTTPS with `COOKIE_SECURE` on, and add a limit on repeated login attempts.

## Settings

Everything adjustable is in [app/config.py](app/config.py): name, currency, how far ahead people
can book, the cancellation window, and the hold time.

## For developers

- Python 3.12 with Starlette, uvicorn and Jinja2 (`pip install -r requirements.txt`); data is in SQLite.
- Run the tests with `python -m unittest discover -s tests`.

| File | Purpose |
|------|---------|
| [app/main.py](app/main.py) | List of pages and who may open each |
| [app/web.py](app/web.py) | Logins, form protection, templates, time zones |
| [app/scheduling.py](app/scheduling.py) | Open times, bookings, appointment status |
| [app/payments.py](app/payments.py) | Payment, refund and income |
| [app/views/](app/views) | The public page, the client's and therapist's pages, the session page |
| [app/static/session.js](app/static/session.js) | Chat on the session page |
| [app/seed.py](app/seed.py) | Starting data |

# Realign Thinking

A small booking site for one therapist. A client sees her profile, prices and open times, signs
the consent form, books and pays for a session or a package, and joins the session by video. It
runs in any phone or computer browser; there is no app to install.

The name is set by `APP_NAME` in [app/config.py](app/config.py). The GitHub repository and the
Render address still carry the earlier working name, "open-door-demo".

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

The therapist profile comes from her published university profile and the prices from her rates
sheet; the sample client is fictional. All of these are set in [app/seed.py](app/seed.py). No
hours are open at the start: clients cannot book until she marks some on her calendar. To start again
with fresh sample data, stop the site and delete the `data` folder.

## What it does

**Clients**
- See the therapist's profile, her prices and her open times, shown in the client's own time zone.
- Sign the online therapy consent form once, before their first booking. They can reopen it to
  update their details, which signs it again.
- Pick a time for a 50-minute session and pay to confirm it. The time is held for 10 minutes
  while they pay.
- Or buy a package of 3, 6 or 12 fifty-minute sessions, then book those sessions without paying
  each time. Packages do not expire.
- Open the session page to join the video call and to chat with the therapist.
- Cancel up to 24 hours before the start: a single session is refunded, a package session goes
  back into the package. After that the client cannot cancel, which is the 100% late fee.

**The therapist**
- Edits her profile, her session price and package prices, and her time zone. She can offer
  another session length later by giving it a price.
- Marks the hours she is open on a calendar of real dates, one week at a time. Each marked hour
  is one session starting on the hour, so a 50-minute session leaves a 10-minute break. Nothing
  is open until she marks it, and nothing repeats; a button copies the week before into a week.
- Connects her Google account once, so that each session gets its own Google Meet.
- Sees upcoming and past appointments, opens session pages, cancels and refunds.
- Opens each client's signed consent form, with their emergency contact and safety details.
- Sees income: single sessions, packages sold with sessions still to use, and refunds.

## The consent form

The wording is in [app/templates/consent.html](app/templates/consent.html), taken from the
practice's own form. Two parts were filled in for the site: the fees clause lists the current
prices, and one sentence was added saying that a late-cancelled package session counts as used.
Each signed form keeps the fees wording it was signed with.

If the wording changes, give `VERSION` in [app/consent.py](app/consent.py) a new value; every
client is then asked to sign again before their next booking. Refunds of unused package sessions
are arranged by the therapist outside the site.

## How video works

Each session gets its own Google Meet, created on the therapist's Google account the first time
that session's page is opened. Both people see a **Join video call** button for that meeting.
The client does not need a Google account: they ask to join, and the therapist lets them in.

Two things have to be done once before this works:

1. **Register the site with Google.** In Google's developer console (console.cloud.google.com),
   create a project, enable the **Google Meet REST API**, set up the consent screen with the
   scope `.../auth/meetings.space.created`, and create an **OAuth client ID** of type "Web
   application" whose authorised redirect address is the site's address followed by
   `/pro/google/callback`. Put the client ID and secret in the host's settings as
   `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`. Publish the consent screen ("In production"),
   otherwise Google ends each approval after seven days.
2. **The therapist approves it.** On her profile page she presses **Connect Google Meet**, signs
   in to Google and allows the site to create meetings for her. The permission covers only
   meetings this site creates. Her approval is kept in the site's database.

Until both are done, or whenever Google cannot be reached, a session uses the **fallback video
link** from her profile, if she has entered one. Only clients with a booked session see either
link, on their session page, from 10 minutes before the start (in demo mode, at any time before
the session ends).

The site itself carries no video. A built-in video call was tried first and removed, because it
could not connect two devices reliably without a relay service. The code for it is in the first
version on GitHub if it is wanted later.

## Put the demo online (Render)

[render.yaml](render.yaml) holds the settings for a free Render web service.

1. Put `app`, `tests`, `README.md`, `requirements.txt`, `run.py` and `render.yaml` in a GitHub
   repository. Leave out the Word document and the `data` folder.
2. In Render, press **New**, then **Blueprint**, and choose the repository. If Render cannot see
   it, make the repository public and paste its address instead.
3. Render asks for `DEMO_PASSWORD` (the password for the two demo logins, kept off the login
   page), `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` (see "How video works"), `MEETING_URL`
   (the fallback video link) and `CONTACT_EMAIL` (the practice's address shown on the consent
   form). All but the first may be left empty.
4. Press **Deploy Blueprint**. Render shows the address, ending in `.onrender.com`.

To publish a later version, upload the changed files to GitHub, then press **Manual Deploy** on
the Render service page.

**What to expect on the free plan**

- The site sleeps after 15 minutes without visitors. The next visit takes about a minute.
- All data is wiped whenever it sleeps or restarts, and the sample data is rebuilt. Everything
  entered on the site is lost then, including the hours marked on the calendar and the
  therapist's Google approval, which she has to give again.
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
- **Consent forms, chat messages and the Google approval are stored as plain text** in the database file. The consent
  form holds personal and safety details, so on the demo only made-up details should be entered.
- **Privacy and professional rules.** Therapy involves health information. Before real clients
  use it, it has to meet the privacy law and professional rules that apply to the therapist and
  to her clients' countries.
- **Security settings for going live.** Turn off `DEMO_MODE`, remove the demo logins, serve the
  site over HTTPS with `COOKIE_SECURE` on, and add a limit on repeated login attempts.

## Settings

Everything adjustable is in [app/config.py](app/config.py): name, currency, the session length
packages are for, how far ahead people can book, the cancellation window, and the hold time.

## For developers

- Python 3.12 with Starlette, uvicorn and Jinja2 (`pip install -r requirements.txt`); data is in SQLite.
- Run the tests with `python -m unittest discover -s tests`.

| File | Purpose |
|------|---------|
| [app/main.py](app/main.py) | List of pages and who may open each |
| [app/web.py](app/web.py) | Logins, form protection, templates, time zones |
| [app/scheduling.py](app/scheduling.py) | Open times, bookings, appointment status |
| [app/payments.py](app/payments.py) | Payment, packages, refund and income |
| [app/consent.py](app/consent.py) | The consent form's fields, checks and signed copies |
| [app/google_meet.py](app/google_meet.py) | The Google approval, and creating a Meet for a session |
| [app/views/](app/views) | The public page, the client's and therapist's pages, the session page |
| [app/templates/consent.html](app/templates/consent.html) | The wording of the consent form |
| [app/static/session.js](app/static/session.js) | Chat on the session page |
| [app/static/calendar.js](app/static/calendar.js) | Press-and-drag marking on the therapist's calendar |
| [app/seed.py](app/seed.py) | Starting data |

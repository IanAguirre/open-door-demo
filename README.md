# Open Door

A small web app for booking paid online sessions with professionals, modelled on what
[Ayadi](https://ayadihealth.co/) does: customers choose a professional, book a time, pay, and
meet by video or chat. It runs in any phone or computer browser; there is no app to install.

"Open Door" is a placeholder name. Change `APP_NAME` in [app/config.py](app/config.py).

## Start it

Double-click `start.bat`, or run:

```
python run.py --open
```

The site opens at http://127.0.0.1:8000. Close the window (or press Ctrl+C) to stop it.

Demo logins, all with the password `demo1234`:

| Role          | Email                  |
|---------------|------------------------|
| Customer      | `customer@example.com` |
| Professional  | `pro@example.com`      |
| Administrator | `admin@example.com`    |

The sample people are fictional. To start again with fresh sample data, stop the site and
delete the `data` folder.

## What it does

**Customers**
- Browse professionals and filter by language and specialty.
- See open times in their own time zone and pick one.
- Pay to confirm. The chosen time is held for 10 minutes while they pay.
- Join the session: video call and text chat on the same page.
- Cancel for a refund up to 24 hours before the start.

**Professionals**
- Sign up, fill in a profile, set a price, session length and time zone.
- Set weekly working hours. Open times are worked out from these.
- See upcoming and past appointments, join sessions, cancel if needed.
- See earnings: total earned, paid out, and awaiting payout.

**Administrator**
- Approve or suspend professionals. New ones are hidden until approved.
- See payments collected, refunds, the platform's share, and what is owed to each professional.
- Record a payout, and cancel and refund any upcoming appointment.

## Try a video call on one computer

1. Log in as the customer in a normal browser window and as the professional in a private
   (incognito) window.
2. In both, open the upcoming session and press **Join session**. Allow the camera and microphone.
3. Mute one side or use headphones, otherwise the two windows will echo.

In demo mode the room can be joined at any time before the session ends. Normally it opens
10 minutes before the start.

## Put the demo online (Render)

This gives you a link to send to someone. [render.yaml](render.yaml) holds the settings, so
Render needs almost no typing. Use personal accounts, not work ones.

**1. Put the files on GitHub**

1. Create a free account at github.com and press **New repository**. Name it `open-door-demo`,
   choose **Private**, and press **Create repository**.
2. On the next page press **uploading an existing file**.
3. From this folder, drag in `app`, `tests`, `README.md`, `requirements.txt`, `run.py` and
   `render.yaml`. Leave out the Word document and the `data` folder.
4. Press **Commit changes**.

**2. Start it on Render**

1. Create a free account at render.com by signing in with GitHub, and allow it to see the
   `open-door-demo` repository.
2. Press **New**, then **Blueprint**, and choose the repository.
3. Render asks for `DEMO_PASSWORD`. Type a password of your own. It replaces `demo1234` for the
   three demo logins and is not shown on the login page.
4. Press **Deploy Blueprint**. After a few minutes Render shows the address, ending in
   `.onrender.com`.

Send that address, the three demo emails above and your password to whoever should try it.

**What to expect on the free plan**

- The site sleeps after 15 minutes without visitors. The next visit takes about a minute.
- All data is wiped whenever it sleeps or restarts, and the sample data is rebuilt.
- Anyone who has the address can sign up. The site asks search engines not to list it.
- For video between two homes, the browsers ask a Google server for each other's address and
  then connect directly. Some mobile and office networks block this; chat still works there.
  A paid relay service (TURN) added to `ICE_SERVERS` fixes those cases.

To take it down, delete the service in Render.

## What is simulated, and what a real launch needs

This version is a working demo, not a finished business.

- **Payments are simulated.** No card details are collected and no money moves. The payment
  code is in [app/payments.py](app/payments.py); a real payment company is connected there. Which
  company to use depends on the countries you serve.
- **Payouts are recorded, not sent.** "Mark as paid" notes that you paid the professional.
- **Video works on one network as shipped.** For calls between different homes or countries the
  browsers need the `ICE_SERVERS` setting, which [render.yaml](render.yaml) fills in for the online
  demo. Phones also need the site to be served over HTTPS before the browser allows the camera;
  Render provides that.
- **No emails.** There are no confirmation or reminder emails yet.
- **English only.** Professionals list the languages they speak, but the site itself is in English.
- **Chat messages are stored as plain text** in the database file.
- **Privacy and licensing.** Therapy involves health information. Before real clients use it you
  need to meet the privacy and professional-licensing rules of each country you serve.
- **Security settings for going live.** Turn off `DEMO_MODE`, remove the demo accounts, serve the
  site over HTTPS with `COOKIE_SECURE` on, add a limit on repeated login attempts, and use a host
  that keeps the data (the free Render plan does not).

## Settings

Everything adjustable is in [app/config.py](app/config.py): name, currency, the platform's share
(20%), how far ahead people can book, the cancellation window, and the hold time.

## For developers

- Python 3.12 with Starlette, uvicorn and Jinja2 (`pip install -r requirements.txt`); data is in SQLite.
- Run the tests with `python -m unittest discover -s tests`.

| File | Purpose |
|------|---------|
| [app/main.py](app/main.py) | List of pages and who may open each |
| [app/web.py](app/web.py) | Logins, form protection, templates, time zones |
| [app/scheduling.py](app/scheduling.py) | Open times, bookings, appointment status |
| [app/payments.py](app/payments.py) | Payment, refund, earnings and payouts |
| [app/views/](app/views) | The pages for each kind of user and the session room |
| [app/static/session.js](app/static/session.js) | Video call and chat in the browser |
| [app/seed.py](app/seed.py) | Sample data |

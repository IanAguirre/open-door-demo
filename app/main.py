from pathlib import Path

from starlette.applications import Starlette
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import config, db, seed
from .views import customer, pro, public, session
from .web import not_found, page

GET, POST = ["GET"], ["POST"]
CLIENT, THERAPIST = ("customer",), ("pro",)
EITHER = ("customer", "pro")


def create_app(db_path=None, demo_data=config.DEMO_MODE):
    path = Path(db_path or config.DB_PATH)
    is_new = not path.exists()
    db.init(path)
    if is_new and demo_data:
        seed.run(path)
    routes = [
        Route("/", page(public.home), methods=GET),
        Route("/book", page(customer.book), methods=POST),
        Route("/login", page(public.login_form), methods=GET),
        Route("/login", page(public.login), methods=POST),
        Route("/register", page(public.register_form), methods=GET),
        Route("/register", page(public.register), methods=POST),
        Route("/logout", page(public.logout), methods=POST),
        Route("/dashboard", page(public.dashboard, EITHER), methods=GET),
        Route("/checkout/{appt_id:int}", page(customer.checkout, CLIENT), methods=GET),
        Route("/checkout/{appt_id:int}/pay", page(customer.pay, CLIENT), methods=POST),
        Route("/appointments", page(customer.appointments, CLIENT), methods=GET),
        Route("/appointments/{appt_id:int}/cancel", page(customer.cancel, EITHER), methods=POST),
        Route("/consent", page(customer.consent_form, CLIENT), methods=GET),
        Route("/consent", page(customer.save_consent, CLIENT), methods=POST),
        Route("/packages/{sessions:int}", page(customer.package_checkout, CLIENT), methods=GET),
        Route("/packages/{sessions:int}/pay", page(customer.package_pay, CLIENT), methods=POST),
        Route("/pro", page(pro.dashboard, THERAPIST), methods=GET),
        Route("/pro/profile", page(pro.profile_form, THERAPIST), methods=GET),
        Route("/pro/profile", page(pro.save_profile, THERAPIST), methods=POST),
        Route("/pro/availability", page(pro.availability_form, THERAPIST), methods=GET),
        Route("/pro/availability", page(pro.save_availability, THERAPIST), methods=POST),
        Route("/pro/income", page(pro.income, THERAPIST), methods=GET),
        Route("/pro/google/connect", page(pro.google_connect, THERAPIST), methods=GET),
        Route("/pro/google/callback", page(pro.google_callback, THERAPIST), methods=GET),
        Route("/pro/google/disconnect", page(pro.google_disconnect, THERAPIST), methods=POST),
        Route("/pro/clients/{user_id:int}/consent", page(pro.client_consent, THERAPIST), methods=GET),
        Route("/session/{appt_id:int}", page(session.room, EITHER), methods=GET),
        Route("/session/{appt_id:int}/events", page(session.events, EITHER), methods=GET),
        Route("/session/{appt_id:int}/events", page(session.send, EITHER), methods=POST),
        Mount("/static", app=StaticFiles(directory=str(config.BASE_DIR / "app" / "static")), name="static"),
    ]
    app = Starlette(routes=routes, exception_handlers={404: not_found})
    app.state.db_path = path
    return app

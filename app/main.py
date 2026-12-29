from pathlib import Path

from starlette.applications import Starlette
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import config, db, seed
from .views import admin, customer, pro, public, session
from .web import not_found, page

GET, POST = ["GET"], ["POST"]
CUSTOMER, PRO, ADMIN = ("customer",), ("pro",), ("admin",)
ANYONE_LOGGED_IN = ("customer", "pro", "admin")
PARTICIPANT = ("customer", "pro")


def create_app(db_path=None, demo_data=config.DEMO_MODE):
    path = Path(db_path or config.DB_PATH)
    is_new = not path.exists()
    db.init(path)
    if is_new and demo_data:
        seed.run(path)
    routes = [
        Route("/", page(public.home), methods=GET),
        Route("/professionals", page(public.professionals), methods=GET),
        Route("/professionals/{pro_id:int}", page(public.professional), methods=GET),
        Route("/professionals/{pro_id:int}/book", page(customer.book), methods=POST),
        Route("/login", page(public.login_form), methods=GET),
        Route("/login", page(public.login), methods=POST),
        Route("/register", page(public.register_form), methods=GET),
        Route("/register", page(public.register), methods=POST),
        Route("/logout", page(public.logout), methods=POST),
        Route("/dashboard", page(public.dashboard, ANYONE_LOGGED_IN), methods=GET),
        Route("/checkout/{appt_id:int}", page(customer.checkout, CUSTOMER), methods=GET),
        Route("/checkout/{appt_id:int}/pay", page(customer.pay, CUSTOMER), methods=POST),
        Route("/appointments", page(customer.appointments, CUSTOMER), methods=GET),
        Route("/appointments/{appt_id:int}/cancel", page(customer.cancel, ANYONE_LOGGED_IN), methods=POST),
        Route("/pro", page(pro.dashboard, PRO), methods=GET),
        Route("/pro/profile", page(pro.profile_form, PRO), methods=GET),
        Route("/pro/profile", page(pro.save_profile, PRO), methods=POST),
        Route("/pro/availability", page(pro.availability_form, PRO), methods=GET),
        Route("/pro/availability", page(pro.save_availability, PRO), methods=POST),
        Route("/pro/earnings", page(pro.earnings, PRO), methods=GET),
        Route("/admin", page(admin.overview, ADMIN), methods=GET),
        Route("/admin/professionals/{pro_id:int}/status", page(admin.set_status, ADMIN), methods=POST),
        Route("/admin/payouts/{pro_id:int}", page(admin.payout, ADMIN), methods=POST),
        Route("/session/{appt_id:int}", page(session.room, PARTICIPANT), methods=GET),
        Route("/session/{appt_id:int}/events", page(session.events, PARTICIPANT), methods=GET),
        Route("/session/{appt_id:int}/events", page(session.send, PARTICIPANT), methods=POST),
        Mount("/static", app=StaticFiles(directory=str(config.BASE_DIR / "app" / "static")), name="static"),
    ]
    app = Starlette(routes=routes, exception_handlers={404: not_found})
    app.state.db_path = path
    return app

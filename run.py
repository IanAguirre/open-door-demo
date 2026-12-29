"""Start the site:  python run.py   (add --open to also open it in the browser)."""
import sys
import threading
import webbrowser

import uvicorn

from app import config, seed
from app.main import create_app

app = create_app()

if __name__ == "__main__":
    url = f"http://{config.HOST}:{config.PORT}"
    print(f"\n{config.APP_NAME} is running at {url}   (press Ctrl+C to stop)")
    if config.DEMO_MODE and config.SHOW_DEMO_PASSWORD:
        print(f"Demo logins, all with the password {config.DEMO_PASSWORD}:")
        for label, email in seed.DEMO_LOGINS:
            print(f"  {label:<14}{email}")
    print()
    if "--open" in sys.argv:
        threading.Timer(1.5, webbrowser.open, [url]).start()
    uvicorn.run(app, host=config.HOST, port=config.PORT, log_level="warning")

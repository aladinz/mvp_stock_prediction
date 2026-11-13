"""Start the local dashboard and open it in a browser."""

import functools
import http.server
from pathlib import Path
import webbrowser


def main() -> None:
    dashboard = Path(__file__).resolve().parent / "dashboard"
    if not (dashboard / "index.html").is_file():
        raise FileNotFoundError(f"Dashboard not found: {dashboard}")

    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(dashboard))
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        url = f"http://127.0.0.1:{server.server_port}/"
        print(f"Dashboard: {url}", flush=True)
        print("Press Ctrl+C to stop the server.", flush=True)
        try:
            if not webbrowser.open(url):
                print("Could not open a browser; open the URL above manually.", flush=True)
        except webbrowser.Error as exc:
            print(f"Could not open a browser: {exc}. Open the URL above manually.", flush=True)

        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nDashboard server stopped.")


if __name__ == "__main__":
    main()

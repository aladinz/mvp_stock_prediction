"""Start the local dashboard and open it in a browser."""

import functools
import http.server
import json
import logging
from pathlib import Path
import threading
import webbrowser


ROOT = Path(__file__).resolve().parent
logger = logging.getLogger(__name__)
_forecast_lock = threading.Lock()


class DashboardHandler(http.server.SimpleHTTPRequestHandler):
    """Serve the dashboard and its loopback-only forecasting API."""

    def _json(self, status: int, data: dict) -> None:
        body = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path == "/api/watchlist":
            try:
                from src.pipeline.runner import load_config

                config = load_config(str(ROOT / "config" / "settings.yaml"))
                self._json(200, {"tickers": config["universe"]["tickers"]})
            except Exception:
                logger.exception("Could not load dashboard watchlist")
                self._json(500, {"error": "Could not load the watchlist; see the dashboard server log."})
            return
        super().do_GET()

    def do_POST(self) -> None:
        if self.path != "/api/forecast":
            self.send_error(404)
            return
        expected_host = f"127.0.0.1:{self.server.server_port}"
        if (self.headers.get("Host") != expected_host
                or self.headers.get("Origin") != f"http://{expected_host}"
                or self.headers.get_content_type() != "application/json"):
            self._json(403, {"error": "Forecast requests must come from this dashboard."})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 1024:
                raise ValueError("Invalid request size.")
            request = json.loads(self.rfile.read(length))
            ticker = request.get("ticker") if isinstance(request, dict) else None
            if not isinstance(ticker, str):
                raise ValueError("A ticker is required.")
        except (ValueError, UnicodeDecodeError) as exc:
            self._json(400, {"error": str(exc)})
            return

        if not _forecast_lock.acquire(blocking=False):
            self._json(429, {"error": "Another forecast is running; please try again."})
            return
        try:
            from src.models.interactive import forecast_ticker
            from src.pipeline.runner import load_config

            config = load_config(str(ROOT / "config" / "settings.yaml"))
            config["data"]["raw_path"] = str(ROOT / config["data"]["raw_path"])
            config["model"]["model_path"] = str(ROOT / config["model"]["model_path"])
            self._json(200, forecast_ticker(ticker, config))
        except ValueError as exc:
            self._json(400, {"error": str(exc)})
        except Exception:
            logger.exception("Forecast failed for %s", ticker)
            self._json(500, {"error": "Forecast failed; see the dashboard server log."})
        finally:
            _forecast_lock.release()


def main() -> None:
    dashboard = ROOT / "dashboard"
    if not (dashboard / "index.html").is_file():
        raise FileNotFoundError(f"Dashboard not found: {dashboard}")

    handler = functools.partial(DashboardHandler, directory=str(dashboard))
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

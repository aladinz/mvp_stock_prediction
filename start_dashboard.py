"""Start the local dashboard and open it in a browser."""

import functools
import http.server
import json
import logging
from pathlib import Path
import sqlite3
import threading
from urllib.parse import parse_qs, urlsplit
import webbrowser


ROOT = Path(__file__).resolve().parent
EVALUATION_HISTORY = ROOT / "data" / "interactive_evaluations.sqlite3"
OPPORTUNITY_HISTORY = ROOT / "data" / "opportunity_history.sqlite3"
PORTFOLIO_PATH = ROOT / "data" / "portfolio.json"
logger = logging.getLogger(__name__)
_forecast_lock = threading.Lock()
_sentiment_lock = threading.Lock()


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
        parsed = urlsplit(self.path)
        if parsed.path == "/favicon.ico":
            self.send_response(204)
            self.send_header("Cache-Control", "public, max-age=86400")
            self.end_headers()
            return
        if parsed.path in ("/api/market-regime", "/api/market-health", "/api/opportunity-history", "/api/opportunity-export", "/api/portfolio", "/api/validation-breadth", "/api/direction-statistics"):
            expected_host = f"127.0.0.1:{self.server.server_port}"
            if self.headers.get("Host") != expected_host:
                self._json(403, {"error": "Requests must come from this dashboard."})
                return
            try:
                if parsed.path == "/api/direction-statistics":
                    from src.opportunities.direction_statistics import direction_statistics
                    from src.pipeline.runner import load_config

                    query = parse_qs(parsed.query)
                    ticker = query.get("ticker", [""])[0]
                    period = int(query.get("period", [""])[0])
                    config = load_config(str(ROOT / "config" / "settings.yaml"))
                    self._json(200, direction_statistics(ticker, period, str(ROOT / config["data"]["raw_path"])))
                elif parsed.path in ("/api/market-regime", "/api/market-health"):
                    from src.opportunities.service import refresh_market, refresh_market_intelligence
                    from src.pipeline.runner import load_config

                    config = load_config(str(ROOT / "config" / "settings.yaml"))
                    raw_path = str(ROOT / config["data"]["raw_path"])
                    if parsed.path == "/api/market-regime":
                        self._json(200, refresh_market(raw_path))
                    else:
                        snapshot = parse_qs(parsed.query).get("market_snapshot", [""])[0]
                        self._json(200, refresh_market_intelligence(raw_path, snapshot))
                elif parsed.path == "/api/validation-breadth":
                    from src.opportunities.service import refresh_validation_breadth

                    snapshot = parse_qs(parsed.query).get("market_snapshot", [""])[0]
                    self._json(200, refresh_validation_breadth(snapshot))
                elif parsed.path == "/api/portfolio":
                    from src.opportunities.portfolio import portfolio_context, read_portfolio
                    from src.pipeline.runner import load_config

                    query = parse_qs(parsed.query)
                    candidate = query.get("ticker", [""])[0]
                    sector = query.get("sector", [""])[0]
                    config = load_config(str(ROOT / "config" / "settings.yaml"))
                    holdings = read_portfolio(PORTFOLIO_PATH)
                    context = portfolio_context(holdings, str(ROOT / config["data"]["raw_path"]), candidate, sector)
                    self._json(200, {"holdings": holdings, "context": context})
                else:
                    from src.opportunities.history import export_history, read_history, summarize_history

                    rows = read_history(OPPORTUNITY_HISTORY)
                    if parsed.path == "/api/opportunity-history":
                        self._json(200, {"rows": rows[:100], "total": len(rows), "summary": summarize_history(rows)})
                    else:
                        body = export_history(rows).encode("utf-8")
                        self.send_response(200)
                        self.send_header("Content-Type", "text/csv; charset=utf-8")
                        self.send_header("Content-Disposition", 'attachment; filename="opportunity_history.csv"')
                        self.send_header("Cache-Control", "no-store")
                        self.send_header("Content-Length", str(len(body)))
                        self.end_headers()
                        self.wfile.write(body)
            except ValueError as exc:
                self._json(400, {"error": str(exc)})
            except RuntimeError as exc:
                logger.warning("Market or opportunity data unavailable: %s", exc)
                self._json(503, {"error": str(exc)})
            except Exception:
                logger.exception("Could not load market or opportunity history")
                self._json(500, {"error": "Market or opportunity history unavailable; see the dashboard server log."})
            return
        if parsed.path == "/api/evaluations":
            expected_host = f"127.0.0.1:{self.server.server_port}"
            if self.headers.get("Host") != expected_host:
                self._json(403, {"error": "Requests must come from this dashboard."})
                return
            try:
                from src.evaluation.interactive_history import load_evaluations
                from src.models.interactive import HORIZONS
                from shared.validation import normalize_yahoo_ticker

                query = parse_qs(parsed.query)
                ticker = query.get("ticker", [""])[0].strip()
                ticker = normalize_yahoo_ticker(ticker) if ticker else ""
                horizon_text = query.get("horizon", [""])[0]
                horizon = int(horizon_text) if horizon_text else None
                offset = int(query.get("offset", ["0"])[0])
                if offset < 0 or offset > 2**63 - 1 or (horizon is not None and horizon not in HORIZONS):
                    raise ValueError("Invalid history filter.")
                self._json(200, load_evaluations(EVALUATION_HISTORY, ticker, horizon, offset))
            except ValueError as exc:
                self._json(400, {"error": str(exc)})
            except Exception:
                logger.exception("Could not load interactive evaluation history")
                self._json(500, {"error": "Could not load evaluation history; see the dashboard server log."})
            return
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
        if self.path not in ("/api/forecast", "/api/sentiment", "/api/opportunity", "/api/opportunity-action", "/api/portfolio", "/api/trade-validation"):
            self.send_error(404)
            return
        expected_host = f"127.0.0.1:{self.server.server_port}"
        if (self.headers.get("Host") != expected_host
                or self.headers.get("Origin") != f"http://{expected_host}"
                or self.headers.get_content_type() != "application/json"):
            length = self.headers.get("Content-Length", "")
            if len(length) <= 4 and length.isdigit() and 0 < int(length) <= 8192:
                self.connection.settimeout(2)
                try:
                    self.rfile.read(int(length))
                except TimeoutError:
                    logger.warning("Timed out draining rejected dashboard request")
            self._json(403, {"error": "Requests must come from this dashboard."})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            max_length = 8192 if self.path == "/api/portfolio" else 1024
            if not 0 < length <= max_length:
                raise ValueError("Invalid request size.")
            request = json.loads(self.rfile.read(length))
            if not isinstance(request, dict):
                raise ValueError("A JSON object is required.")
            ticker = request.get("ticker")
            if self.path in ("/api/forecast", "/api/sentiment", "/api/opportunity", "/api/trade-validation") and not isinstance(ticker, str):
                raise ValueError("A ticker is required.")
        except (ValueError, UnicodeDecodeError) as exc:
            self._json(400, {"error": str(exc)})
            return

        if self.path in ("/api/opportunity-action", "/api/portfolio"):
            try:
                if self.path == "/api/opportunity-action":
                    from src.opportunities.history import set_snapshot_action

                    set_snapshot_action(OPPORTUNITY_HISTORY, request.get("snapshot_id"), request.get("action"))
                    self._json(200, {"updated": True})
                else:
                    from src.opportunities.portfolio import delete_holding, save_holding

                    if request.get("operation") == "save":
                        self._json(200, {"holding": save_holding(PORTFOLIO_PATH, request.get("holding"))})
                    elif request.get("operation") == "delete":
                        delete_holding(PORTFOLIO_PATH, request.get("id"))
                        self._json(200, {"deleted": True})
                    else:
                        raise ValueError("Unknown portfolio operation.")
            except ValueError as exc:
                self._json(400, {"error": str(exc)})
            except (OSError, sqlite3.Error):
                logger.exception("Could not update local journal or portfolio")
                self._json(500, {"error": "Could not update local data; see the dashboard server log."})
            return

        lock = _sentiment_lock if self.path == "/api/sentiment" else _forecast_lock
        if not lock.acquire(blocking=False):
            self._json(429, {"error": "Another request is running; please try again."})
            return
        try:
            if self.path in ("/api/forecast", "/api/opportunity", "/api/trade-validation"):
                from src.evaluation.interactive_history import save_evaluation
                from src.models.interactive import forecast_ticker
                from src.pipeline.runner import load_config

                config = load_config(str(ROOT / "config" / "settings.yaml"))
                config["data"]["raw_path"] = str(ROOT / config["data"]["raw_path"])
                config["model"]["model_path"] = str(ROOT / config["model"]["model_path"])
                if self.path == "/api/trade-validation":
                    from src.opportunities.service import validate_candidate_trade

                    snapshot_id = request.get("market_snapshot")
                    if not isinstance(snapshot_id, str):
                        raise ValueError("A valid market snapshot is required.")
                    self._json(200, validate_candidate_trade(
                        ticker, snapshot_id, request.get("inputs"), config["data"]["raw_path"],
                    ))
                elif self.path == "/api/opportunity":
                    from src.opportunities.service import calculate_candidate

                    horizon = request.get("horizon")
                    snapshot_id = request.get("market_snapshot")
                    if type(horizon) is not int or not isinstance(snapshot_id, str):
                        raise ValueError("A valid horizon and market snapshot are required.")
                    self._json(200, calculate_candidate(
                        ticker, horizon, snapshot_id, config, OPPORTUNITY_HISTORY, EVALUATION_HISTORY,
                    ))
                else:
                    forecast = forecast_ticker(ticker, config)
                    save_evaluation(EVALUATION_HISTORY, forecast)
                    self._json(200, forecast)
            else:
                from sentiment_engine.interactive import recent_sentiment

                self._json(200, recent_sentiment(ticker))
        except ValueError as exc:
            self._json(400, {"error": str(exc)})
        except RuntimeError as exc:
            logger.warning("Dashboard request failed for %s: %s", ticker, exc)
            self._json(503, {"error": str(exc)})
        except Exception:
            logger.exception("Dashboard request failed for %s", ticker)
            self._json(500, {"error": "Request failed; see the dashboard server log."})
        finally:
            lock.release()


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

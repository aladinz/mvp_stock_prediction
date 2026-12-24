import http.server
import json
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest
import start_dashboard
from src.models import interactive
from sentiment_engine import interactive as sentiment_interactive


def test_launcher_serves_dashboard_from_any_directory(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    browser_called = threading.Event()
    servers = []
    urls = []
    server_class = http.server.ThreadingHTTPServer

    def create_server(*args, **kwargs):
        server = server_class(*args, **kwargs)
        servers.append(server)
        return server

    def open_browser(url):
        urls.append(url)
        browser_called.set()
        return False

    monkeypatch.setattr(start_dashboard.http.server, "ThreadingHTTPServer", create_server)
    monkeypatch.setattr(start_dashboard.webbrowser, "open", open_browser)
    thread = threading.Thread(target=start_dashboard.main, daemon=True)
    thread.start()

    try:
        assert browser_called.wait(timeout=5)
        with urlopen(urls[0], timeout=5) as response:
            assert response.status == 200
            assert b"Stock Prediction Engine" in response.read()
        with urlopen(urls[0] + "data/predictions.csv", timeout=5) as response:
            assert response.status == 200
        with urlopen(urls[0] + "favicon.ico", timeout=5) as response:
            assert response.status == 204
        assert "open the URL above manually" in capsys.readouterr().out
    finally:
        if servers:
            servers[0].shutdown()
        thread.join(timeout=5)

    assert not thread.is_alive()


def test_forecast_api_requires_same_origin(monkeypatch, tmp_path):
    from src.evaluation import interactive_history

    monkeypatch.setattr(interactive, "forecast_ticker", lambda ticker, config: {"ticker": ticker})
    monkeypatch.setattr(interactive_history, "save_evaluation", lambda path, forecast: None)
    handler = start_dashboard.functools.partial(
        start_dashboard.DashboardHandler, directory=str(tmp_path)
    )
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}"
    try:
        body = json.dumps({"ticker": "TEST"}).encode()
        request = Request(url + "/api/forecast", body, {
            "Content-Type": "application/json", "Origin": url,
        })
        with urlopen(request, timeout=5) as response:
            assert json.load(response) == {"ticker": "TEST"}
        request = Request(url + "/api/forecast", body, {
            "Content-Type": "application/json", "Origin": "http://example.com",
        })
        with pytest.raises(HTTPError) as error:
            urlopen(request, timeout=5)
        assert error.value.code == 403
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_sentiment_api_is_same_origin_and_reports_errors(monkeypatch, tmp_path):
    def recent_sentiment(ticker):
        if ticker == "BAD":
            raise ValueError("No recent headlines.")
        return {"ticker": ticker, "headline_count": 1}

    monkeypatch.setattr(sentiment_interactive, "recent_sentiment", recent_sentiment)
    handler = start_dashboard.functools.partial(
        start_dashboard.DashboardHandler, directory=str(tmp_path)
    )
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}"
    try:
        def request(ticker, origin):
            body = json.dumps({"ticker": ticker}).encode()
            return Request(url + "/api/sentiment", body, {
                "Content-Type": "application/json", "Origin": origin,
            })

        with urlopen(request("TEST", url), timeout=5) as response:
            assert json.load(response) == {"ticker": "TEST", "headline_count": 1}
        with pytest.raises(HTTPError) as error:
            urlopen(request("BAD", url), timeout=5)
        assert error.value.code == 400
        assert json.load(error.value)["error"] == "No recent headlines."
        with pytest.raises(HTTPError) as error:
            urlopen(request("TEST", "http://example.com"), timeout=5)
        assert error.value.code == 403
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_validation_api_same_origin_and_no_implicit_journal_write(monkeypatch, tmp_path):
    from src.opportunities import service

    calls = []

    def validate(ticker, snapshot, inputs, raw_path):
        calls.append((ticker, snapshot, inputs))
        return {"ticker": ticker, "recommendation": "LOG OPEN TRADE"}

    monkeypatch.setattr(service, "validate_candidate_trade", validate)
    handler = start_dashboard.functools.partial(start_dashboard.DashboardHandler, directory=str(tmp_path))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}"
    body = json.dumps({"ticker": "TEST", "market_snapshot": "snapshot", "inputs": {"account_equity": 1000}}).encode()
    try:
        def request(origin):
            return Request(url + "/api/trade-validation", body, {
                "Content-Type": "application/json", "Origin": origin,
            })

        with pytest.raises(HTTPError) as error:
            urlopen(request("http://example.com"), timeout=5)
        assert error.value.code == 403
        assert calls == []
        with urlopen(request(url), timeout=5) as response:
            assert json.load(response)["recommendation"] == "LOG OPEN TRADE"
        assert calls == [("TEST", "snapshot", {"account_equity": 1000})]
        assert list(tmp_path.iterdir()) == []
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_validation_breadth_api_checks_host_and_snapshot(monkeypatch, tmp_path):
    from src.opportunities import service

    calls = []

    def breadth(snapshot):
        calls.append(snapshot)
        return {"percent": 64.5, "snapshot_id": snapshot}

    monkeypatch.setattr(service, "refresh_validation_breadth", breadth)
    handler = start_dashboard.functools.partial(start_dashboard.DashboardHandler, directory=str(tmp_path))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}"
    try:
        with pytest.raises(HTTPError) as error:
            urlopen(Request(url + "/api/validation-breadth?market_snapshot=abc", headers={"Host": "example.com"}), timeout=5)
        assert error.value.code == 403
        assert not calls
        with urlopen(url + "/api/validation-breadth?market_snapshot=abc", timeout=5) as response:
            assert json.load(response)["percent"] == 64.5
        assert calls == ["abc"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_direction_statistics_api_checks_host_and_reports_invalid_period(monkeypatch, tmp_path):
    from src.opportunities import direction_statistics

    calls = []

    def calculate(ticker, period, raw_path):
        calls.append((ticker, period))
        if period not in (20, 60, 90, 120):
            raise ValueError("Invalid period.")
        return {"ticker": ticker, "period": period}

    monkeypatch.setattr(direction_statistics, "direction_statistics", calculate)
    handler = start_dashboard.functools.partial(start_dashboard.DashboardHandler, directory=str(tmp_path))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/api/direction-statistics?ticker=TEST&period="
    try:
        with pytest.raises(HTTPError) as error:
            urlopen(Request(url + "20", headers={"Host": "example.com"}), timeout=5)
        assert error.value.code == 403
        assert calls == []
        with urlopen(url + "60", timeout=5) as response:
            assert json.load(response) == {"ticker": "TEST", "period": 60}
        with pytest.raises(HTTPError) as error:
            urlopen(url + "21", timeout=5)
        assert error.value.code == 400
        assert json.load(error.value)["error"] == "Invalid period."
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_forecast_saves_history_and_history_api_filters(monkeypatch, tmp_path):
    row = {
        "trading_days": 5, "model": "LogisticRegression", "holdout_training_samples": 100,
        "holdout_start": "2025-01-01", "holdout_end": "2026-01-01",
        "holdout_outcome_end": "2026-01-08", "holdout_accuracy": 0.6,
        "holdout_precision": 0.5, "holdout_recall": 0.7, "holdout_f1": 0.58,
        "holdout_auc_roc": 0.62, "holdout_samples": 30,
    }
    monkeypatch.setattr(interactive, "forecast_ticker", lambda ticker, config: {
        "ticker": ticker, "as_of": "2026-02-01", "forecasts": [row],
    })
    monkeypatch.setattr(start_dashboard, "EVALUATION_HISTORY", tmp_path / "history.sqlite3")
    handler = start_dashboard.functools.partial(
        start_dashboard.DashboardHandler, directory=str(tmp_path)
    )
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}"
    try:
        body = json.dumps({"ticker": "TEST"}).encode()
        request = Request(url + "/api/forecast", body, {
            "Content-Type": "application/json", "Origin": url,
        })
        with urlopen(request, timeout=5) as response:
            assert json.load(response)["ticker"] == "TEST"
        with urlopen(url + "/api/evaluations?ticker=TEST&horizon=5", timeout=5) as response:
            result = json.load(response)
        assert len(result["rows"]) == 1
        assert result["rows"][0]["accuracy"] == 0.6
        assert result["rows"][0]["outcome_end"] == "2026-01-08"
        with urlopen(url + "/api/evaluations?ticker=OTHER", timeout=5) as response:
            assert json.load(response)["rows"] == []
        with pytest.raises(HTTPError) as error:
            urlopen(url + "/api/evaluations?horizon=2", timeout=5)
        assert error.value.code == 400
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_opportunity_api_checks_origin_and_reports_errors(monkeypatch, tmp_path):
    from src.opportunities import service

    def candidate(ticker, horizon, snapshot_id, config, history, evaluations):
        if snapshot_id != "valid":
            raise ValueError("Market snapshot has expired; refresh the watchlist.")
        return {"ticker": ticker, "horizon": horizon, "trade_score": None}

    monkeypatch.setattr(service, "calculate_candidate", candidate)
    monkeypatch.setattr(service, "refresh_market", lambda path: {"snapshot_id": "valid", "regime": "BULL"})
    monkeypatch.setattr(start_dashboard, "OPPORTUNITY_HISTORY", tmp_path / "opportunities.sqlite3")
    handler = start_dashboard.functools.partial(start_dashboard.DashboardHandler, directory=str(tmp_path))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}"
    try:
        with urlopen(url + "/api/market-regime", timeout=5) as response:
            assert json.load(response)["snapshot_id"] == "valid"
        with urlopen(url + "/api/opportunity-history", timeout=5) as response:
            assert json.load(response)["summary"]["samples"] == 0
        with urlopen(url + "/api/opportunity-export", timeout=5) as response:
            assert b"transaction_cost" in response.read()

        def post(data, origin=url):
            return Request(url + "/api/opportunity", json.dumps(data).encode(), {
                "Content-Type": "application/json", "Origin": origin,
            })

        with urlopen(post({"ticker": "TEST", "horizon": 5, "market_snapshot": "valid"}), timeout=5) as response:
            assert json.load(response)["trade_score"] is None
        for data, origin, code in [
            ({"ticker": "TEST", "horizon": 5, "market_snapshot": "valid"}, "http://example.com", 403),
            ({"ticker": "TEST", "horizon": "5", "market_snapshot": "valid"}, url, 400),
            ({"ticker": "TEST", "horizon": 5, "market_snapshot": "expired"}, url, 400),
        ]:
            with pytest.raises(HTTPError) as error:
                urlopen(post(data, origin), timeout=5)
            assert error.value.code == code
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_local_portfolio_and_journal_api(monkeypatch, tmp_path):
    from src.opportunities.history import save_snapshot, read_history
    from src.pipeline import runner

    monkeypatch.setattr(start_dashboard, "PORTFOLIO_PATH", tmp_path / "portfolio.json")
    monkeypatch.setattr(start_dashboard, "OPPORTUNITY_HISTORY", tmp_path / "opportunities.sqlite3")
    monkeypatch.setattr(runner, "load_config", lambda path: {"data": {"raw_path": str(tmp_path / "raw")}})
    snapshot_id = save_snapshot(start_dashboard.OPPORTUNITY_HISTORY, {
        "recorded_at": "2026-12-05T16:00:00+00:00", "ticker": "TEST", "as_of": "2026-12-04",
        "horizon": 5, "metadata": {"sector": "Tech", "exchange": "NMS"}, "market": {"regime": "BULL"},
        "trade_score": {"score": 82, "classification": "High Conviction"},
        "sentiment": {"score": 0.1, "headline_count": 1}, "model_score": 0.6,
    })
    handler = start_dashboard.functools.partial(start_dashboard.DashboardHandler, directory=str(tmp_path))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}"
    def post(path, body, origin=url):
        return Request(url + path, json.dumps(body).encode(), {"Content-Type": "application/json", "Origin": origin})
    try:
        body = {"operation": "save", "holding": {
            "ticker": "TEST", "shares": 1, "market_value": 100, "cost_basis": None,
            "account_type": "Roth IRA", "asset_class": "Individual Stock",
            "sector": "Tech", "date_added": "2026-12-05",
        }}
        with pytest.raises(HTTPError) as error:
            urlopen(post("/api/portfolio", body, "http://example.com"), timeout=5)
        assert error.value.code == 403
        assert not start_dashboard.PORTFOLIO_PATH.exists()
        with urlopen(post("/api/portfolio", body), timeout=5) as response:
            holding_id = json.load(response)["holding"]["id"]
        with urlopen(url + "/api/portfolio?ticker=TEST&sector=Tech", timeout=5) as response:
            assert json.load(response)["context"]["candidate_held"]
        with urlopen(post("/api/opportunity-action", {"snapshot_id": snapshot_id, "action": "missed"}), timeout=5):
            pass
        assert read_history(start_dashboard.OPPORTUNITY_HISTORY)[0]["action"] == "missed"
        with urlopen(post("/api/portfolio", {"operation": "delete", "id": holding_id}), timeout=5):
            pass
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)

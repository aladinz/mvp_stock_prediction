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
        assert "open the URL above manually" in capsys.readouterr().out
    finally:
        if servers:
            servers[0].shutdown()
        thread.join(timeout=5)

    assert not thread.is_alive()


def test_forecast_api_requires_same_origin(monkeypatch, tmp_path):
    monkeypatch.setattr(interactive, "forecast_ticker", lambda ticker, config: {"ticker": ticker})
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

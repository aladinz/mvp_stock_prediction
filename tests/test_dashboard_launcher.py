import http.server
import threading
from urllib.request import urlopen

import start_dashboard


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

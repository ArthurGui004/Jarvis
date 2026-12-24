import json
from urllib.error import URLError

from fastapi.testclient import TestClient

from jarvis.launcher import _open_when_ready, is_jarvis_running, run
from jarvis.main import create_app
from tests.test_conversation import configure, create_password, csrf_token


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def read(self):
        return json.dumps(self.payload).encode("utf-8")


def test_launcher_health_probe_only_accepts_jarvis(monkeypatch):
    monkeypatch.setattr("jarvis.launcher.urllib.request.urlopen", lambda *_args, **_kwargs: FakeResponse({"status": "ok", "service": "jarvis"}))
    assert is_jarvis_running("http://127.0.0.1:8123")

    monkeypatch.setattr("jarvis.launcher.urllib.request.urlopen", lambda *_args, **_kwargs: FakeResponse({"status": "ok", "service": "other"}))
    assert not is_jarvis_running("http://127.0.0.1:8123")

    def unavailable(*_args, **_kwargs):
        raise URLError("connection refused")

    monkeypatch.setattr("jarvis.launcher.urllib.request.urlopen", unavailable)
    assert not is_jarvis_running("http://127.0.0.1:8123")


def test_launcher_reuses_existing_jarvis_without_starting_second_server(monkeypatch):
    opened = []
    monkeypatch.setattr("jarvis.launcher.is_jarvis_running", lambda: True)
    monkeypatch.setattr("jarvis.launcher.webbrowser.open", opened.append)
    monkeypatch.setattr("jarvis.launcher.is_port_in_use", lambda: True)

    assert run() == 0
    assert opened == ["http://127.0.0.1:8000"]


def test_launcher_opens_browser_after_health_endpoint_is_ready(monkeypatch):
    opened = []
    monkeypatch.setattr("jarvis.launcher.is_jarvis_running", lambda _url: True)

    _open_when_ready(opened.append, base_url="http://127.0.0.1:8123", timeout=0.1)

    assert opened == ["http://127.0.0.1:8123"]


def test_launcher_does_not_take_another_service_port(monkeypatch):
    monkeypatch.setattr("jarvis.launcher.is_jarvis_running", lambda: False)
    monkeypatch.setattr("jarvis.launcher.is_port_in_use", lambda: True)
    monkeypatch.setattr("jarvis.launcher.uvicorn.Server.run", lambda _server: (_ for _ in ()).throw(AssertionError("server must not start")))

    assert run() == 1


def test_shutdown_requires_authentication_and_csrf_and_calls_injected_callback(tmp_path):
    projects = tmp_path / "projects"
    obsidian = tmp_path / "obsidian"
    projects.mkdir()
    obsidian.mkdir()
    shutdown_calls = []
    app = create_app(data_dir=tmp_path / "data", shutdown_callback=lambda: shutdown_calls.append(True))
    client = TestClient(app, base_url="http://127.0.0.1")

    unauthenticated = client.post("/api/shutdown", headers={"x-csrf-token": "no-token"}, follow_redirects=False)
    assert unauthenticated.status_code == 303
    assert unauthenticated.headers["location"] == "/setup"
    assert not shutdown_calls

    create_password(client)
    configure(client, projects, obsidian)
    page = client.get("/")
    assert 'id="shutdown-app"' in page.text

    missing_csrf = client.post("/api/shutdown")
    assert missing_csrf.status_code == 403
    assert not shutdown_calls

    stopped = client.post("/api/shutdown", headers={"x-csrf-token": csrf_token(client)})
    assert stopped.status_code == 200
    assert stopped.json() == {"status": "shutting_down"}
    assert shutdown_calls == [True]


def test_shutdown_without_launcher_callback_explains_terminal_fallback(tmp_path):
    client = TestClient(create_app(data_dir=tmp_path / "data"), base_url="http://127.0.0.1")
    create_password(client)
    projects = tmp_path / "projects"
    obsidian = tmp_path / "obsidian"
    projects.mkdir()
    obsidian.mkdir()
    configure(client, projects, obsidian)

    response = client.post("/api/shutdown", headers={"x-csrf-token": csrf_token(client)})

    assert response.status_code == 503
    assert "Ctrl+C" in response.json()["detail"]

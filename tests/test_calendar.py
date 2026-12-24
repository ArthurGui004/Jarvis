import asyncio
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from jarvis.main import create_app
from jarvis.providers.google_calendar import (
    CALENDAR_READONLY_SCOPE,
    GoogleCalendarProvider,
)
from jarvis.providers.calendar_base import CalendarIntegrationError


class CsrfParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.token = ""

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "meta" and attributes.get("name") == "csrf-token":
            self.token = attributes.get("content", "")
        if tag == "input" and attributes.get("name") == "csrf_token":
            self.token = attributes.get("value", "")


class FakeCalendarProvider:
    def __init__(self, events=None):
        self.events = events or []
        self.calls = []
        self.fail_next = False
        self.exchange_calls = []
        self.fail_exchange = False

    def authorization_url(self, redirect_uri, state):
        from urllib.parse import urlencode

        self.calls.append(("authorize", redirect_uri, state))
        return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode({"scope": CALENDAR_READONLY_SCOPE, "state": state})

    async def exchange_code(self, code, redirect_uri):
        self.exchange_calls.append((code, redirect_uri))
        if self.fail_exchange:
            raise CalendarIntegrationError("Falha simulada ao conectar ao Google Agenda.")

    async def list_events(self, time_min, time_max):
        self.calls.append(("list", time_min, time_max))
        if self.fail_next:
            self.fail_next = False
            raise CalendarIntegrationError("Falha simulada ao consultar a agenda.")
        return self.events


def make_ready_client(tmp_path, provider):
    data_dir = tmp_path / "jarvis"
    app = create_app(data_dir=data_dir, calendar_provider=provider)
    client = TestClient(app, base_url="http://127.0.0.1")
    setup = client.get("/setup")
    token = csrf_token(setup.text)
    assert client.post("/setup", data={"password": "senha-local-segura-2026", "csrf_token": token}, follow_redirects=False).status_code == 303
    projects = tmp_path / "projects"
    obsidian = tmp_path / "obsidian"
    projects.mkdir()
    obsidian.mkdir()
    config_page = client.get("/configure")
    response = client.post(
        "/configure",
        data={
            "projects_dir": str(projects),
            "obsidian_dir": str(obsidian),
            "calendar_keywords": "entrevista, aniversário",
            "csrf_token": csrf_token(config_page.text),
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    return client


def csrf_token(html):
    parser = CsrfParser()
    parser.feed(html)
    return parser.token


def test_events_use_seven_day_window_classify_and_render_both_groups(tmp_path):
    provider = FakeCalendarProvider([
        {"id": "exam", "summary": "Prova de matemática", "start": {"dateTime": "2026-12-25T09:00:00-03:00"}},
        {"id": "deadline", "summary": "Entrega", "description": "Projeto", "colorId": "10", "start": {"date": "2026-12-26"}},
        {"id": "red", "summary": "Evento especial", "colorId": "11", "start": {"date": "2026-12-26"}},
        {"id": "demolay", "summary": "Reuniao da DeMolay", "start": {"date": "2026-12-26"}},
        {"id": "custom", "summary": "Entrevista", "start": {"dateTime": "2026-12-27T10:00:00-03:00"}},
        {"id": "other", "summary": "Cinema", "start": {"dateTime": "2026-12-28T18:00:00-03:00"}},
    ])
    client = make_ready_client(tmp_path, provider)

    home = client.get("/")
    assert home.status_code == 200
    assert 'id="calendar-important"' in home.text
    assert 'id="calendar-secondary"' in home.text
    assert "calendar.js" in home.text
    response = client.get("/api/calendar/events")
    assert response.status_code == 200
    data = response.json()
    assert [event["id"] for event in data["important"]] == ["exam", "deadline", "red", "demolay", "custom"]
    assert [event["id"] for event in data["secondary"]] == ["other"]
    assert "regra fixa" in data["important"][0]["importance_reasons"]
    assert "evento vermelho ou verde" in data["important"][1]["importance_reasons"]
    assert "evento vermelho ou verde" in data["important"][2]["importance_reasons"]
    assert "regra fixa" in data["important"][3]["importance_reasons"]
    assert "palavra-chave personalizada" in data["important"][4]["importance_reasons"]
    start = datetime.fromisoformat(data["window_start"].replace("Z", "+00:00"))
    end = datetime.fromisoformat(data["window_end"].replace("Z", "+00:00"))
    assert (end - start).days == 7
    assert provider.calls[0][0] == "list"
    config = client.app.state.auth_store.config()
    assert config["calendar_keywords"] == ["entrevista", "aniversário"]


def test_fixed_keywords_match_words_without_substring_false_positives(tmp_path):
    provider = FakeCalendarProvider([
        {"id": "false-positive", "summary": "Aprovação final", "start": {"date": "2026-12-25"}},
        {"id": "accented", "summary": "PRAZO para entrega", "start": {"date": "2026-12-26"}},
    ])
    client = make_ready_client(tmp_path, provider)
    data = client.get("/api/calendar/events").json()
    assert [event["id"] for event in data["important"]] == ["accented"]
    assert [event["id"] for event in data["secondary"]] == ["false-positive"]


def test_oauth_flow_is_simulated_and_uses_read_only_scope(tmp_path):
    provider = FakeCalendarProvider()
    client = make_ready_client(tmp_path, provider)
    start = client.get("/api/calendar/oauth/start", follow_redirects=False)
    assert start.status_code == 302
    query = parse_qs(urlsplit(start.headers["location"]).query)
    assert query["scope"] == [CALENDAR_READONLY_SCOPE]
    state = query["state"][0]
    cookie = client.cookies.get("jarvis_session")
    assert "samesite=lax" in start.headers["set-cookie"].lower()
    callback = client.get("/api/calendar/oauth/callback", params={"code": "fake-code", "state": state}, headers={"sec-fetch-site": "cross-site", "sec-fetch-mode": "navigate", "sec-fetch-dest": "document", "cookie": f"jarvis_session={cookie}"}, follow_redirects=False)
    assert callback.status_code == 303
    assert len(provider.exchange_calls) == 1
    assert provider.exchange_calls[0][0] == "fake-code"
    assert not any(call[0] in {"insert", "update", "delete"} for call in provider.calls)


@pytest.mark.parametrize("state", ["wrong", "", "á"])
def test_oauth_callback_rejects_invalid_or_non_ascii_state_without_500(tmp_path, state):
    client = make_ready_client(tmp_path, FakeCalendarProvider())
    start = client.get("/api/calendar/oauth/start", follow_redirects=False)
    response = client.get("/api/calendar/oauth/callback", params={"code": "fake-code", "state": state}, headers={"sec-fetch-site": "cross-site"}, follow_redirects=False)
    assert response.status_code == 403


def test_oauth_callback_displays_cancel_and_exchange_errors(tmp_path):
    provider = FakeCalendarProvider()
    client = make_ready_client(tmp_path, provider)
    start = client.get("/api/calendar/oauth/start", follow_redirects=False)
    cancelled = client.get("/api/calendar/oauth/callback", params={"error": "access_denied"}, headers={"sec-fetch-site": "cross-site"}, follow_redirects=False)
    assert cancelled.status_code == 303
    assert "cancelada" in client.get("/").text

    start = client.get("/api/calendar/oauth/start", follow_redirects=False)
    query = parse_qs(urlsplit(start.headers["location"]).query)
    provider.fail_exchange = True
    failed = client.get("/api/calendar/oauth/callback", params={"code": "fake-code", "state": query["state"][0]}, headers={"sec-fetch-site": "cross-site"}, follow_redirects=False)
    assert failed.status_code == 303
    assert "Não foi possível concluir a conexão" in client.get("/").text
    assert "Falha simulada ao conectar" not in client.get("/").text


def test_configure_post_without_keywords_preserves_existing_list(tmp_path):
    client = make_ready_client(tmp_path, FakeCalendarProvider())
    before = client.app.state.auth_store.config()["calendar_keywords"]
    page = client.get("/configure")
    response = client.post("/configure", data={"projects_dir": str(tmp_path / "projects"), "obsidian_dir": str(tmp_path / "obsidian"), "csrf_token": csrf_token(page.text)}, follow_redirects=False)
    assert response.status_code == 303
    assert client.app.state.auth_store.config()["calendar_keywords"] == before


def test_calendar_failure_returns_retryable_error_and_refresh_recovers(tmp_path):
    provider = FakeCalendarProvider([{"id": "ok", "summary": "Reunião", "start": {"date": "2026-12-25"}}])
    client = make_ready_client(tmp_path, provider)
    provider.fail_next = True
    failed = client.get("/api/calendar/events")
    assert failed.status_code == 503
    assert failed.json()["retry"] is True
    assert "Falha simulada" not in failed.json()["detail"]
    assert "tente novamente" in failed.json()["detail"]
    log_path = tmp_path / "jarvis" / "logs" / "jarvis.log"
    assert "Falha simulada ao consultar a agenda" in log_path.read_text(encoding="utf-8")
    token = csrf_token(client.get("/").text)
    assert client.post("/api/calendar/refresh").status_code == 403
    assert client.post("/api/calendar/refresh", headers={"x-csrf-token": token, "origin": "https://example.com"}).status_code == 403
    retried = client.post("/api/calendar/refresh", headers={"x-csrf-token": token})
    assert retried.status_code == 200
    assert [item["id"] for item in retried.json()["secondary"]] == ["ok"]


def test_google_adapter_builds_read_only_get_without_network(tmp_path, monkeypatch):
    provider = GoogleCalendarProvider(tmp_path, client_id="client-id", client_secret="client-secret")
    authorization = parse_qs(urlsplit(provider.authorization_url("http://127.0.0.1/callback", "state123")).query)
    assert authorization["scope"] == [CALENDAR_READONLY_SCOPE]
    captured = []

    monkeypatch.setattr(provider, "_read_token", lambda: {"access_token": "fake", "expires_at": 9999999999})

    def fake_request(request):
        captured.append(request)
        return {"items": [{"id": "read-only-event", "summary": "Evento"}]}

    monkeypatch.setattr(provider, "_request_json", fake_request)
    events = asyncio.run(provider.list_events("2026-12-24T00:00:00Z", "2026-12-31T00:00:00Z"))
    assert events[0]["id"] == "read-only-event"
    assert len(captured) == 1
    assert captured[0].method == "GET"
    assert "/events?" in captured[0].full_url
    query = parse_qs(urlsplit(captured[0].full_url).query)
    assert query["singleEvents"] == ["true"]
    assert query["orderBy"] == ["startTime"]
    assert query["timeMin"] == ["2026-12-24T00:00:00Z"]
    assert query["timeMax"] == ["2026-12-31T00:00:00Z"]

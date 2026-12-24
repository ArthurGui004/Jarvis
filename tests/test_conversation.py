import json
from html.parser import HTMLParser

import pytest
from fastapi.testclient import TestClient

from jarvis.main import create_app
from jarvis.providers.fake import FakeModelProvider

class TokenParser(HTMLParser):
    token = ""

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "meta" and values.get("name") == "csrf-token":
            self.token = values.get("content", "")


class FormTokenParser(HTMLParser):
    token = ""

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "input" and values.get("name") == "csrf_token":
            self.token = values.get("value", "")


def csrf_token(client):
    parser = TokenParser()
    parser.feed(client.get("/").text)
    return parser.token


def create_password(client):
    page = client.get("/setup")
    form = FormTokenParser()
    form.feed(page.text)
    return client.post("/setup", data={"password": "senha-local-segura-2026", "csrf_token": form.token}, follow_redirects=False)


def configure(client, projects, obsidian):
    page = client.get("/configure")
    form = FormTokenParser()
    form.feed(page.text)
    return client.post("/configure", data={"projects_dir": str(projects), "obsidian_dir": str(obsidian), "csrf_token": form.token}, follow_redirects=False)


def ready_client(tmp_path, provider):
    projects = tmp_path / "projects"
    obsidian = tmp_path / "obsidian"
    projects.mkdir()
    obsidian.mkdir()
    client = TestClient(
        create_app(data_dir=tmp_path / "jarvis", model_provider=provider),
        base_url="http://127.0.0.1",
    )
    create_password(client)
    configure(client, projects, obsidian)
    return client


def post_message(client, message="abrir o projeto Jarvis"):
    return client.post(
        "/api/conversation",
        json={"message": message},
        headers={"x-csrf-token": csrf_token(client)},
    )


def test_conversation_validates_intent_and_derives_tool_in_backend(tmp_path):
    provider = FakeModelProvider(json.dumps({
        "intent": "open_project",
        "parameters": {"project_name": "Jarvis"},
        "reply": "Vou preparar o projeto.",
    }))
    client = ready_client(tmp_path, provider)

    response = post_message(client)

    assert response.status_code == 200
    assert response.json() == {
        "intent": "open_project",
        "parameters": {"project_name": "Jarvis"},
        "reply": "Vou preparar o projeto.",
        "tool": "projects.open_project",
    }
    assert provider.messages == ["abrir o projeto Jarvis"]


@pytest.mark.parametrize("model_output", [
    '{"intent":"unknown","parameters":{},"reply":"não"}',
    '{"intent":"unsupported","parameters":{},"reply":"não disponível"}',
    '{"intent":"open_project","parameters":{"project_name":"Jarvis","command":"rm -rf /"},"reply":"ok"}',
    '{"intent":"open_project","parameters":{},"reply":"ok"}',
    '{"intent":"chat","parameters":{},"reply":"ok","tool":"shell"}',
    'isto não é JSON',
])
def test_invalid_or_unsupported_model_intent_is_rejected(tmp_path, model_output):
    client = ready_client(tmp_path, FakeModelProvider(model_output))

    response = post_message(client)

    assert response.status_code == 422


def test_conversation_is_gated_by_authentication_and_configuration(tmp_path):
    client = TestClient(create_app(data_dir=tmp_path / "jarvis", model_provider=FakeModelProvider("{}")), base_url="http://127.0.0.1")
    response = client.post("/api/conversation", json={"message": "oi"}, follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/setup"

    create_password(client)
    configure_page = client.get("/configure")
    parser = FormTokenParser()
    parser.feed(configure_page.text)
    incomplete = client.post("/api/conversation", json={"message": "oi"}, headers={"x-csrf-token": parser.token}, follow_redirects=False)
    assert incomplete.status_code == 303
    assert incomplete.headers["location"] == "/configure"


def test_conversation_rejects_missing_csrf_and_external_origin(tmp_path):
    client = ready_client(tmp_path, FakeModelProvider('{"intent":"chat","parameters":{},"reply":"Oi."}'))
    missing = client.post("/api/conversation", json={"message": "oi"})
    token = csrf_token(client)
    external = client.post("/api/conversation", json={"message": "oi"}, headers={"x-csrf-token": token, "origin": "https://example.com"})

    assert missing.status_code == 403
    assert external.status_code == 403


def test_gemini_provider_without_key_fails_without_network(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "")
    client = ready_client(tmp_path, None)

    response = post_message(client, "oi")

    assert response.status_code == 503
    assert response.json()["detail"] == "GEMINI_API_KEY não está configurada."

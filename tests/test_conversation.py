import json
from html.parser import HTMLParser

import pytest
from fastapi.testclient import TestClient
from google.genai import _api_client

from jarvis.main import create_app
from jarvis.providers.gemini import GeminiProvider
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
    (projects / "Jarvis").mkdir()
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
    assert {key: value for key, value in response.json().items() if key != "pending_action"} == {
        "intent": "open_project", "parameters": {"project_name": "Jarvis"},
        "reply": "Vou preparar o projeto.", "tool": "projects.open_project",
    }
    assert response.json()["pending_action"]["target"] == {"project_path": str((tmp_path / "projects" / "Jarvis").resolve())}
    assert provider.messages == ["abrir o projeto Jarvis"]


@pytest.mark.parametrize("model_output", [
    '{"intent":"unknown","parameters":{},"reply":"não"}',
    '{"intent":"unsupported","parameters":{},"reply":"não disponível"}',
    '{"intent":"open_project","parameters":{"project_name":"Jarvis","command":"rm -rf /"},"reply":"ok"}',
    '{"intent":"open_project","parameters":{},"reply":"ok"}',
    '{"intent":"chat","parameters":{},"reply":"ok","tool":"shell"}',
    '{"intent":"chat","parameters":{},"reply":"   "}',
    'isto não é JSON',
])
def test_invalid_or_unsupported_model_intent_is_rejected(tmp_path, model_output):
    client = ready_client(tmp_path, FakeModelProvider(model_output))

    response = post_message(client)

    assert response.status_code == 422


def test_mixed_request_asks_before_running_supported_part(tmp_path):
    provider = FakeModelProvider(json.dumps({
        "intent": "mixed",
        "parameters": {},
        "reply": "Posso executar somente a pesquisa sobre o tema solicitado? Se sim, envie esse pedido separadamente.",
    }))
    client = ready_client(tmp_path, provider)

    response = post_message(client, "Pesquise sobre segurança e depois envie um e-mail.")

    assert response.status_code == 200
    data = response.json()
    assert data["intent"] == "mixed"
    assert data["tool"] is None
    assert data.get("pending_action") is None
    assert "somente a pesquisa" in data["reply"]
    assert client.get("/api/conversation/pending").json() == {"pending_action": None}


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


def test_gemini_sdk_schema_reaches_stub_transport_and_returns_valid_intent(tmp_path, monkeypatch):
    model_json = json.dumps({
        "intent": "open_project",
        "project_name": "Jarvis",
        "query": "",
        "reply": "  Vou abrir o projeto.  ",
    })
    captured = {}

    def fake_request(self, http_method, path, request_dict, http_options=None):
        captured["method"] = http_method
        captured["path"] = path
        captured["request"] = request_dict
        return _api_client.SdkHttpResponse(
            headers={"content-type": "application/json"},
            body=json.dumps({
                "candidates": [{
                    "content": {"parts": [{"text": model_json}], "role": "model"},
                    "finishReason": "STOP",
                }],
            }),
        )

    monkeypatch.setattr(_api_client.BaseApiClient, "request", fake_request)
    client = ready_client(tmp_path, GeminiProvider(api_key="test-only-key"))

    response = post_message(client)

    assert response.status_code == 200
    assert {key: value for key, value in response.json().items() if key != "pending_action"} == {
        "intent": "open_project", "parameters": {"project_name": "Jarvis"},
        "reply": "Vou abrir o projeto.", "tool": "projects.open_project",
    }
    assert response.json()["pending_action"]["target"] == {"project_path": str((tmp_path / "projects" / "Jarvis").resolve())}
    assert captured["method"] == "post"
    assert "generateContent" in captured["path"]
    serialized_request = json.dumps(captured["request"], default=str)
    assert "responseSchema" in serialized_request or "response_schema" in serialized_request
    assert "project_name" in serialized_request and "query" in serialized_request
    assert "additionalProperties" not in serialized_request


def test_gemini_mixed_intent_is_schema_validated_and_does_not_dispatch(tmp_path, monkeypatch):
    model_json = json.dumps({
        "intent": "mixed",
        "project_name": "",
        "query": "",
        "reply": "Posso executar somente a pesquisa? Reenvie essa parte separadamente.",
    })

    def fake_request(self, http_method, path, request_dict, http_options=None):
        return _api_client.SdkHttpResponse(
            headers={"content-type": "application/json"},
            body=json.dumps({
                "candidates": [{
                    "content": {"parts": [{"text": model_json}], "role": "model"},
                    "finishReason": "STOP",
                }],
            }),
        )

    monkeypatch.setattr(_api_client.BaseApiClient, "request", fake_request)
    client = ready_client(tmp_path, GeminiProvider(api_key="test-only-key"))

    response = post_message(client, "Pesquise sobre segurança e depois envie um e-mail.")

    assert response.status_code == 200
    assert response.json()["intent"] == "mixed"
    assert response.json()["tool"] is None
    assert response.json().get("pending_action") is None
    assert client.get("/api/conversation/pending").json() == {"pending_action": None}


def test_invalid_gemini_sdk_response_returns_422(tmp_path, monkeypatch):
    model_json = json.dumps({
        "intent": "open_project",
        "project_name": "",
        "query": "unexpected query",
        "reply": "Não consigo validar essa intenção.",
    })

    def fake_request(self, http_method, path, request_dict, http_options=None):
        return _api_client.SdkHttpResponse(
            headers={"content-type": "application/json"},
            body=json.dumps({
                "candidates": [{
                    "content": {"parts": [{"text": model_json}], "role": "model"},
                    "finishReason": "STOP",
                }],
            }),
        )

    monkeypatch.setattr(_api_client.BaseApiClient, "request", fake_request)
    client = ready_client(tmp_path, GeminiProvider(api_key="test-only-key"))

    response = post_message(client)

    assert response.status_code == 422
    assert "open_project" in response.json()["detail"]


def test_empty_gemini_model_uses_default(monkeypatch):
    monkeypatch.setenv("GEMINI_MODEL", "   ")
    assert GeminiProvider(api_key="test-only-key").model == "gemini-3.8-flash"


def test_unexpected_provider_exception_becomes_controlled_503(tmp_path):
    class BrokenProvider:
        async def generate_intent(self, message):
            raise RuntimeError("provider internals")

    client = ready_client(tmp_path, BrokenProvider())

    response = post_message(client, "oi")

    assert response.status_code == 503
    assert response.json()["detail"] == "O provedor configurado não conseguiu responder."


class RecordingExecutor:
    def __init__(self):
        self.calls = []

    def execute(self, tool, target):
        self.calls.append((tool, dict(target)))
        return {"done": True}


def pending_action_client(tmp_path, executor):
    provider = FakeModelProvider(json.dumps({
        "intent": "open_project", "parameters": {"project_name": "Jarvis"}, "reply": "Posso abrir o projeto.",
    }))
    client = TestClient(create_app(data_dir=tmp_path / "jarvis", model_provider=provider, action_executor=executor), base_url="http://127.0.0.1")
    create_password(client)
    (tmp_path / "projects").mkdir(exist_ok=True)
    (tmp_path / "obsidian").mkdir(exist_ok=True)
    (tmp_path / "projects" / "Jarvis").mkdir(exist_ok=True)
    configure(client, tmp_path / "projects", tmp_path / "obsidian")
    return client


def resolve_action(client, action_id, decision, **extra):
    return client.post(
        "/api/conversation/confirmation",
        json={"action_id": action_id, "decision": decision, **extra},
        headers={"x-csrf-token": csrf_token(client)},
    )


def test_sensitive_action_waits_for_explicit_confirmation_and_target_is_immutable(tmp_path):
    executor = RecordingExecutor()
    client = pending_action_client(tmp_path, executor)
    result = post_message(client).json()
    action = result["pending_action"]
    assert executor.calls == []
    assert client.get("/api/conversation/pending").json()["pending_action"] == action
    assert action["description"].startswith("Abrir Jarvis no editor (")
    assert action["target"] == {"project_path": str((tmp_path / "projects" / "Jarvis").resolve())}

    tampered = resolve_action(client, action["id"], "confirm", target={"project_name": "Outro"})
    assert tampered.status_code == 422
    assert executor.calls == []

    confirmed = resolve_action(client, action["id"], "confirm")
    assert confirmed.status_code == 200
    assert executor.calls == [("projects.open_project", {"project_path": str((tmp_path / "projects" / "Jarvis").resolve())})]
    assert client.get("/api/conversation/pending").json() == {"pending_action": None}
    repeated = resolve_action(client, action["id"], "confirm")
    assert repeated.status_code == 409
    assert len(executor.calls) == 1


def test_cancellation_discards_pending_action_without_execution(tmp_path):
    executor = RecordingExecutor()
    client = pending_action_client(tmp_path, executor)
    action = post_message(client).json()["pending_action"]
    cancelled = resolve_action(client, action["id"], "cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert client.get("/api/conversation/pending").json() == {"pending_action": None}
    assert executor.calls == []


@pytest.mark.parametrize("decision", ["approve", "yes", ""])
def test_invalid_decisions_do_not_execute_or_discard_action(tmp_path, decision):
    executor = RecordingExecutor()
    client = pending_action_client(tmp_path, executor)
    action = post_message(client).json()["pending_action"]
    response = resolve_action(client, action["id"], decision)
    assert response.status_code == 422
    assert executor.calls == []
    assert client.get("/api/conversation/pending").json()["pending_action"]["id"] == action["id"]


def test_pending_confirmation_does_not_survive_process_restart(tmp_path):
    executor = RecordingExecutor()
    client = pending_action_client(tmp_path, executor)
    action = post_message(client).json()["pending_action"]

    restarted = TestClient(create_app(data_dir=tmp_path / "jarvis", model_provider=FakeModelProvider("{}"), action_executor=executor), base_url="http://127.0.0.1")
    page = restarted.get("/login")
    form = FormTokenParser()
    form.feed(page.text)
    assert restarted.post("/login", data={"password": "senha-local-segura-2026", "csrf_token": form.token}, follow_redirects=False).status_code == 303
    configure(restarted, tmp_path / "projects", tmp_path / "obsidian")

    assert restarted.get("/api/conversation/pending").json() == {"pending_action": None}
    response = resolve_action(restarted, action["id"], "confirm")
    assert response.status_code == 409
    assert executor.calls == []

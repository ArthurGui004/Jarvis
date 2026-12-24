import asyncio
import json
from logging.handlers import RotatingFileHandler
from types import SimpleNamespace

from google import genai

from jarvis.diagnostics import configure_logging, log_error
from jarvis.providers import gemini
from jarvis.providers.base import ProviderUnavailableError
from tests.test_conversation import csrf_token, ready_client


class ServiceUnavailable(Exception):
    status_code = 503


def stub_gemini_client(monkeypatch):
    models = SimpleNamespace(generate_content=lambda **kwargs: None)
    monkeypatch.setattr(genai, "Client", lambda api_key: SimpleNamespace(models=models))


def test_gemini_retries_only_transient_failures_with_bounded_backoff(monkeypatch):
    stub_gemini_client(monkeypatch)
    attempts = []
    delays = []

    async def fake_to_thread(function, **kwargs):
        attempts.append(kwargs)
        if len(attempts) < 3:
            raise ServiceUnavailable("temporary upstream outage")
        return SimpleNamespace(text=json.dumps({
            "intent": "chat", "project_name": "", "query": "", "reply": "Pronto."
        }))

    async def fake_sleep(delay):
        delays.append(delay)

    monkeypatch.setattr(gemini.asyncio, "to_thread", fake_to_thread)
    monkeypatch.setattr(gemini.asyncio, "sleep", fake_sleep)
    response = asyncio.run(gemini.GeminiProvider(api_key="test-key").generate_intent("oi"))

    assert json.loads(response)["reply"] == "Pronto."
    assert len(attempts) == 3
    assert delays == [0.1, 0.2]


def test_gemini_does_not_retry_permanent_failure(monkeypatch):
    stub_gemini_client(monkeypatch)
    attempts = []

    async def fake_to_thread(function, **kwargs):
        attempts.append(kwargs)
        error = RuntimeError("invalid request")
        error.status_code = 400
        raise error

    monkeypatch.setattr(gemini.asyncio, "to_thread", fake_to_thread)
    try:
        asyncio.run(gemini.GeminiProvider(api_key="test-key").generate_intent("oi"))
    except ProviderUnavailableError:
        pass
    else:
        raise AssertionError("A falha permanente deveria ser controlada como indisponibilidade.")
    assert len(attempts) == 1


def test_rotating_diagnostics_redact_credentials_and_bound_retention(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-secret-value")
    logger = configure_logging(tmp_path)
    log_error(logger, "test operation", RuntimeError(
        "api_key=test-gemini-secret-value access_token=private-token Bearer abc.def"
    ))
    handler = next(item for item in logger.handlers if isinstance(item, RotatingFileHandler))
    contents = (tmp_path / "logs" / "jarvis.log").read_text(encoding="utf-8")

    assert handler.maxBytes == 1_000_000
    assert handler.backupCount == 3
    assert "RuntimeError" in contents
    assert "[redacted]" in contents
    assert "test-gemini-secret-value" not in contents
    assert "private-token" not in contents
    assert "abc.def" not in contents


def test_offline_provider_failure_does_not_disable_local_ui_or_project_search(tmp_path):
    class OfflineProvider:
        async def generate_intent(self, message):
            raise ConnectionError("offline")

    client = ready_client(tmp_path, OfflineProvider())
    assert client.get("/").status_code == 200
    conversation = client.post(
        "/api/conversation", json={"message": "oi"}, headers={"x-csrf-token": csrf_token(client)}
    )
    assert conversation.status_code == 503
    assert "offline" not in conversation.json()["detail"]
    token = csrf_token(client)
    local = client.post("/api/projects/search", json={"name": "Jarvis"}, headers={"x-csrf-token": token})
    assert local.status_code == 200
    assert len(local.json()["matches"]) == 1

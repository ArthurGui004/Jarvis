import json

from fastapi.testclient import TestClient

from jarvis.main import create_app
from jarvis.providers.research_base import ResearchResult, ResearchSource
from jarvis.providers.fake import FakeModelProvider
from tests.test_conversation import configure, create_password, csrf_token


class FakeResearchProvider:
    async def research(self, topic):
        return ResearchResult("Resumo com fontes verificáveis.", (ResearchSource("Fonte A", "https://example.org/a"),))


class FakeCalendarProvider:
    def __init__(self):
        self.calls = []

    def authorization_url(self, redirect_uri, state):
        return "https://example.org/oauth"

    async def exchange_code(self, code, redirect_uri):
        return None

    async def list_events(self, time_min, time_max):
        self.calls.append((time_min, time_max))
        return [{"id": "evt-1", "summary": "Prova de matemática", "start": {"date": "2026-12-25"}}]


def ready_client(tmp_path, model, research=None, calendar=None):
    projects = tmp_path / "projects"
    obsidian = tmp_path / "obsidian"
    projects.mkdir()
    obsidian.mkdir()
    client = TestClient(
        create_app(
            data_dir=tmp_path / "jarvis",
            model_provider=model,
            research_provider=research,
            calendar_provider=calendar,
        ),
        base_url="http://127.0.0.1",
    )
    create_password(client)
    configure(client, projects, obsidian)
    return client, obsidian


def send(client, message):
    return client.post(
        "/api/conversation",
        json={"message": message},
        headers={"x-csrf-token": csrf_token(client)},
    )


def test_research_intent_runs_without_confirmation_and_saves_to_obsidian(tmp_path):
    model = FakeModelProvider(json.dumps({
        "intent": "research", "parameters": {"query": "computação quântica"}, "reply": "Vou pesquisar.",
    }))
    client, obsidian = ready_client(tmp_path, model, FakeResearchProvider())

    response = send(client, "Pesquise computação quântica")

    assert response.status_code == 200
    data = response.json()
    assert data["research"]["summary"] == "Resumo com fontes verificáveis."
    assert data["research"]["sources"] == [{"title": "Fonte A", "url": "https://example.org/a"}]
    assert "Pesquisa salva em:" in data["reply"]
    assert client.get("/api/conversation/pending").json() == {"pending_action": None}
    assert list((obsidian / "99 - Jarvis" / "Pesquisas").glob("*.md"))


def test_calendar_intent_reads_events_without_confirmation(tmp_path):
    model = FakeModelProvider(json.dumps({
        "intent": "calendar", "parameters": {"query": "próximos eventos"}, "reply": "Vou consultar sua agenda.",
    }))
    calendar = FakeCalendarProvider()
    client, _ = ready_client(tmp_path, model, FakeResearchProvider(), calendar)

    response = send(client, "O que tenho na agenda?")

    assert response.status_code == 200
    data = response.json()
    assert data["calendar"]["important"][0]["summary"] == "Prova de matemática"
    assert "Prova de matemática" in data["reply"]
    assert client.get("/api/conversation/pending").json() == {"pending_action": None}
    assert len(calendar.calls) == 1

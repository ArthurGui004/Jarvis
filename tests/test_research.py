from html.parser import HTMLParser

from fastapi.testclient import TestClient

from jarvis.main import create_app
from jarvis.providers.research_base import ResearchResult, ResearchSource


class FakeResearchProvider:
    def __init__(self):
        self.topics = []

    async def research(self, topic):
        self.topics.append(topic)
        return ResearchResult("Resumo objetivo sobre o assunto.", (ResearchSource("Fonte confiável", "https://example.org/fonte"),))


class TokenParser(HTMLParser):
    token = ""

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "input" and values.get("name") == "csrf_token":
            self.token = values.get("value", "")


def ready_client(tmp_path, provider):
    data_dir = tmp_path / "data"
    obsidian = tmp_path / "vault"
    obsidian.mkdir()
    client = TestClient(create_app(data_dir=data_dir, research_provider=provider), base_url="http://127.0.0.1")
    page = client.get("/setup")
    parser = TokenParser()
    parser.feed(page.text)
    client.post("/setup", data={"password": "senha-local-segura-2026", "csrf_token": parser.token}, follow_redirects=False)
    projects = tmp_path / "projects"
    projects.mkdir()
    page = client.get("/configure")
    parser = TokenParser()
    parser.feed(page.text)
    client.post("/configure", data={"projects_dir": str(projects), "obsidian_dir": str(obsidian), "csrf_token": parser.token}, follow_redirects=False)
    return client


def post_research(client, topic):
    page = client.get("/")
    # CSRF is exposed as a meta value on the authenticated home.
    import re
    token = re.search(r'<meta name="csrf-token" content="([^"]+)"', page.text).group(1)
    return client.post("/api/research", json={"topic": topic}, headers={"x-csrf-token": token})


def test_research_http_formats_sources_and_saves_to_obsidian_without_overwrite(tmp_path):
    provider = FakeResearchProvider()
    client = ready_client(tmp_path, provider)
    first = post_research(client, "Inteligência artificial")
    assert first.status_code == 200
    result = first.json()
    assert result["summary"] == "Resumo objetivo sobre o assunto."
    assert result["sources"] == [{"title": "Fonte confiável", "url": "https://example.org/fonte"}]
    path = tmp_path / "vault" / "99 - Jarvis" / "Pesquisas" / "Inteligência-artificial.md"
    assert path.exists()
    assert "# Pesquisa: Inteligência artificial" in path.read_text(encoding="utf-8")
    assert "[Fonte confiável](https://example.org/fonte)" in path.read_text(encoding="utf-8")
    second = post_research(client, "Inteligência artificial")
    assert second.status_code == 200
    assert (path.parent / "Inteligência-artificial-2.md").exists()
    assert provider.topics == ["Inteligência artificial", "Inteligência artificial"]


def test_research_rejects_missing_csrf(tmp_path):
    client = ready_client(tmp_path, FakeResearchProvider())
    assert client.post("/api/research", json={"topic": "Tema"}).status_code == 403


def test_research_uses_vault_updated_through_configuration(tmp_path):
    client = ready_client(tmp_path, FakeResearchProvider())
    new_vault = tmp_path / "vault-novo"
    new_vault.mkdir()
    page = client.get("/configure")
    parser = TokenParser()
    parser.feed(page.text)
    projects = tmp_path / "projects"
    response = client.post("/configure", data={"projects_dir": str(projects), "obsidian_dir": str(new_vault), "csrf_token": parser.token}, follow_redirects=False)
    assert response.status_code == 303
    result = post_research(client, "Tema atualizado")
    assert result.status_code == 200
    assert (new_vault / "99 - Jarvis" / "Pesquisas" / "Tema-atualizado.md").exists()
    assert not (tmp_path / "vault" / "99 - Jarvis" / "Pesquisas" / "Tema-atualizado.md").exists()


def test_research_failure_is_generic_retryable_and_logged(tmp_path):
    class OfflineResearchProvider:
        async def research(self, topic):
            raise RuntimeError("upstream private detail")

    client = ready_client(tmp_path, OfflineResearchProvider())
    response = post_research(client, "Tema offline")
    assert response.status_code == 503
    assert response.json()["retry"] is True
    assert "upstream private detail" not in response.json()["detail"]
    log = (tmp_path / "data" / "logs" / "jarvis.log").read_text(encoding="utf-8")
    assert "upstream private detail" in log

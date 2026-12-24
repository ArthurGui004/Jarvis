from html.parser import HTMLParser


def test_homepage_renders_after_first_access_and_configuration(client):
    class CsrfParser(HTMLParser):
        token = None

        def handle_starttag(self, tag, attrs):
            attributes = dict(attrs)
            if tag == "input" and attributes.get("name") == "csrf_token":
                self.token = attributes.get("value")

    setup = client.get("/setup")
    parser = CsrfParser()
    parser.feed(setup.text)
    created = client.post(
        "/setup",
        data={"password": "senha-local-segura-2026", "csrf_token": parser.token},
        follow_redirects=False,
    )
    assert created.status_code == 303

    data_dir = client.app.state.auth_store.config_path.parent
    projects = data_dir / "projects"
    obsidian = data_dir / "obsidian"
    projects.mkdir()
    obsidian.mkdir()
    config_page = client.get("/configure")
    parser = CsrfParser()
    parser.feed(config_page.text)
    saved = client.post(
        "/configure",
        data={"projects_dir": str(projects), "obsidian_dir": str(obsidian), "csrf_token": parser.token},
        follow_redirects=False,
    )
    assert saved.status_code == 303

    home = client.get("/")
    assert home.status_code == 200
    assert 'id="chat-panel"' in home.text
    assert "Configurar pastas" in home.text
    assert 'id="message-input"' in home.text
    assert 'id="voice-input"' in home.text
    assert 'id="voice-action"' in home.text
    assert 'id="voice-status"' in home.text
    assert 'id="retry-message"' in home.text
    assert 'id="retry-message"' in home.text
    assert 'id="shutdown-app"' not in home.text
    script = client.get("/static/js/app.js")
    assert script.status_code == 200
    assert "webkitSpeechRecognition" in script.text
    assert "window.confirm('Encerrar o servidor Jarvis? Isso desconectará esta interface.')" in script.text
    assert "fetch('/api/shutdown'" in script.text
    assert "SpeechSynthesisUtterance" in script.text
    assert "startRecognition('confirmation')" in script.text
    assert "Comando não reconhecido" in script.text

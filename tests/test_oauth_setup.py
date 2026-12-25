from html.parser import HTMLParser
import json

from fastapi.testclient import TestClient

from jarvis.main import create_app
from jarvis.providers.google_calendar import GoogleCalendarProvider


class FormParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.token = ""

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "input" and values.get("name") == "csrf_token":
            self.token = values.get("value", "")


def test_google_oauth_credentials_round_trip_in_local_data_dir(tmp_path):
    provider = GoogleCalendarProvider(tmp_path)
    provider.save_client_credentials("client-id.apps.googleusercontent.com", "secret-value")

    loaded = GoogleCalendarProvider(tmp_path)

    assert loaded.client_id == "client-id.apps.googleusercontent.com"
    assert loaded.client_secret == "secret-value"
    saved = json.loads((tmp_path / "google_calendar_client.json").read_text(encoding="utf-8"))
    assert saved == {"client_id": "client-id.apps.googleusercontent.com", "client_secret": "secret-value"}


def test_configuration_page_displays_saved_calendar_keywords_and_oauth_fields(tmp_path):
    client = TestClient(create_app(data_dir=tmp_path / "data"), base_url="http://127.0.0.1")
    setup = client.get("/setup")
    parser = FormParser()
    parser.feed(setup.text)
    client.post("/setup", data={"password": "senha-local-segura-2026", "csrf_token": parser.token}, follow_redirects=False)

    projects = tmp_path / "projects"
    obsidian = tmp_path / "obsidian"
    projects.mkdir()
    obsidian.mkdir()
    page = client.get("/configure")
    parser = FormParser()
    parser.feed(page.text)
    client.post(
        "/configure",
        data={
            "projects_dir": str(projects),
            "obsidian_dir": str(obsidian),
            "calendar_keywords": "consulta, apresentação",
            "google_client_id": "client-id",
            "google_client_secret": "client-secret",
            "csrf_token": parser.token,
        },
        follow_redirects=False,
    )

    saved_credentials = tmp_path / "data" / "google_calendar_client.json"
    assert json.loads(saved_credentials.read_text(encoding="utf-8"))["client_secret"] == "client-secret"
    configured_page = client.get("/configure")
    assert 'value="consulta, apresentação"' in configured_page.text
    assert 'value="client-id"' in configured_page.text
    assert "Já configurado" in configured_page.text

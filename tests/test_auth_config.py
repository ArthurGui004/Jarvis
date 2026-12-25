import json
from html.parser import HTMLParser
from pathlib import Path

from fastapi.testclient import TestClient

from jarvis.auth import DEFAULT_CONFIG
from jarvis.main import create_app


def local_client(app):
    return TestClient(app, base_url="http://127.0.0.1")


class FormParser(HTMLParser):
    """Read form inputs without depending on HTML attribute ordering."""

    def __init__(self):
        super().__init__()
        self.values = {}

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "input" and attributes.get("name"):
            self.values[attributes["name"]] = attributes.get("value", "")
        if tag == "meta" and attributes.get("name") == "csrf-token":
            self.values["csrf_token"] = attributes.get("content", "")


def csrf_from(response):
    parser = FormParser()
    parser.feed(response.text)
    return parser.values["csrf_token"]


def create_password(client, password="senha-local-segura-2026"):
    setup = client.get("/setup")
    response = client.post(
        "/setup",
        data={"password": password, "csrf_token": csrf_from(setup)},
        follow_redirects=False,
    )
    return response


def configure(client, projects_dir, obsidian_dir, token=None, **headers):
    if token is None:
        token = csrf_from(client.get("/configure"))
    return client.post(
        "/configure",
        data={"projects_dir": str(projects_dir), "obsidian_dir": str(obsidian_dir), "csrf_token": token},
        follow_redirects=False,
        headers=headers,
    )


def test_first_access_hashes_password_outside_config_and_routes_to_onboarding(tmp_path):
    client = local_client(create_app(data_dir=tmp_path / "jarvis"))
    assert create_password(client).status_code == 303
    home = client.get("/", follow_redirects=False)
    assert home.status_code == 303
    assert home.headers["location"] == "/configure"

    config = client.app.state.auth_store.config_path
    auth = client.app.state.auth_store.auth_path
    assert json.loads(config.read_text(encoding="utf-8")) == DEFAULT_CONFIG
    auth_data = json.loads(auth.read_text(encoding="utf-8"))
    assert "senha-local-segura-2026" not in auth.read_text(encoding="utf-8")
    assert auth_data["password_hash"].startswith("$argon2")
    assert client.get("/api/projects", follow_redirects=False).headers["location"] == "/configure"


def test_missing_and_invalid_config_generate_defaults(tmp_path):
    missing = local_client(create_app(data_dir=tmp_path / "missing"))
    assert json.loads(missing.app.state.auth_store.config_path.read_text(encoding="utf-8")) == DEFAULT_CONFIG
    assert missing.get("/health").status_code == 200
    assert missing.get("/login", follow_redirects=False).headers["location"] == "/setup"

    invalid_dir = tmp_path / "invalid"
    invalid_dir.mkdir()
    (invalid_dir / "config.json").write_text("{ invalid", encoding="utf-8")
    invalid = local_client(create_app(data_dir=invalid_dir))
    assert json.loads(invalid.app.state.auth_store.config_path.read_text(encoding="utf-8")) == DEFAULT_CONFIG
    create_password(invalid)
    response = invalid.get("/", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/configure"


def test_config_drops_secret_fields_instead_of_persisting_them(tmp_path):
    data_dir = tmp_path / "jarvis"
    data_dir.mkdir()
    (data_dir / "config.json").write_text(
        json.dumps({"projects_dir": "", "gemini_api_key": "secret", "password_hash": "plaintext"}),
        encoding="utf-8",
    )
    client = local_client(create_app(data_dir=data_dir))

    config_text = client.app.state.auth_store.config_path.read_text(encoding="utf-8")
    assert "secret" not in config_text
    assert "plaintext" not in config_text


def test_configuration_form_validates_saves_and_unlocks_homepage(tmp_path):
    projects = tmp_path / "projects"
    obsidian = tmp_path / "obsidian"
    projects.mkdir()
    obsidian.mkdir()
    client = local_client(create_app(data_dir=tmp_path / "jarvis"))
    create_password(client)

    response = client.get("/configure")
    assert response.status_code == 200
    token = csrf_from(response)
    invalid = configure(client, tmp_path / "missing", obsidian, token)
    assert invalid.status_code == 400
    assert "pasta existente" in invalid.text

    saved = configure(client, projects, obsidian, token)
    assert saved.status_code == 303
    assert client.get("/").status_code == 200
    assert "Configurar pastas" in client.get("/").text
    assert client.get("/configure").status_code == 200
    config = json.loads(client.app.state.auth_store.config_path.read_text(encoding="utf-8"))
    assert config["projects_dir"] == str(projects.resolve())
    assert config["obsidian_dir"] == str(obsidian.resolve())
    assert "password" not in json.dumps(config).lower()
    assert "gemini_api_key" not in config


def test_config_post_rejects_missing_csrf_and_external_origin(tmp_path):
    projects = tmp_path / "projects"
    obsidian = tmp_path / "obsidian"
    projects.mkdir()
    obsidian.mkdir()
    client = local_client(create_app(data_dir=tmp_path / "jarvis"))
    create_password(client)
    client.get("/configure")

    missing = client.post("/configure", data={"projects_dir": str(projects), "obsidian_dir": str(obsidian)})
    assert missing.status_code == 403
    external = configure(client, projects, obsidian, origin="https://example.com")
    assert external.status_code == 403
    cross_site = configure(client, projects, obsidian, **{"sec-fetch-site": "cross-site"})
    assert cross_site.status_code == 403
    spoofed_host = client.get("/health", headers={"host": "example.com"})
    assert spoofed_host.status_code == 403


def test_login_setup_guard_logout_and_process_restart(tmp_path):
    data_dir = tmp_path / "jarvis"
    client = local_client(create_app(data_dir=data_dir))
    assert client.get("/", follow_redirects=False).headers["location"] == "/setup"
    assert create_password(client).status_code == 303

    projects = tmp_path / "projects"
    obsidian = tmp_path / "obsidian"
    projects.mkdir()
    obsidian.mkdir()
    configure(client, projects, obsidian)
    old_csrf = csrf_from(client.get("/"))

    reset = client.post("/setup", data={"password": "outra-senha-proibida", "csrf_token": old_csrf}, follow_redirects=False)
    assert reset.status_code == 303
    assert client.app.state.auth_store.verify_password("senha-local-segura-2026")
    assert not client.app.state.auth_store.verify_password("outra-senha-proibida")

    client.post("/logout", data={"csrf_token": old_csrf}, follow_redirects=False)
    assert client.get("/", follow_redirects=False).headers["location"] == "/login"
    login = client.get("/login")
    wrong = client.post("/login", data={"password": "senha-errada", "csrf_token": csrf_from(login)}, follow_redirects=False)
    assert wrong.status_code == 401
    login = client.get("/login")
    accepted = client.post("/login", data={"password": "senha-local-segura-2026", "csrf_token": csrf_from(login)}, follow_redirects=False)
    assert accepted.status_code == 303
    assert csrf_from(client.get("/")) != old_csrf

    restarted = local_client(create_app(data_dir=data_dir))
    assert restarted.get("/", follow_redirects=False).headers["location"] == "/login"


def test_form_posts_without_session_csrf_are_rejected(tmp_path):
    fresh_dir = tmp_path / "fresh"
    fresh = local_client(create_app(data_dir=fresh_dir))
    setup = fresh.post("/setup", data={"password": "senha-local-segura-2026"}, follow_redirects=False)
    assert setup.status_code == 403
    assert not fresh.app.state.auth_store.auth_path.exists()

    existing_dir = tmp_path / "existing"
    existing = local_client(create_app(data_dir=existing_dir))
    create_password(existing)
    store = existing.app.state.auth_store
    no_cookie = local_client(create_app(data_dir=existing_dir))
    for password in ("senha-errada", "senha-local-segura-2026"):
        response = no_cookie.post("/login", data={"password": password}, follow_redirects=False)
        assert response.status_code == 403
    assert not no_cookie.cookies

    projects = tmp_path / "projects-no-csrf"
    obsidian = tmp_path / "obsidian-no-csrf"
    projects.mkdir()
    obsidian.mkdir()
    assert no_cookie.post("/configure", data={"projects_dir": str(projects), "obsidian_dir": str(obsidian)}, follow_redirects=False).status_code == 403
    assert no_cookie.post("/logout", follow_redirects=False).status_code == 403
    assert store.has_password()


def test_local_secrets_and_config_are_ignored_by_git():
    import subprocess

    root = Path(__file__).resolve().parents[1]
    for filename in (".env", "config.json", "auth.json", "google_calendar_token.json"):
        result = subprocess.run(["git", "check-ignore", "-q", filename], cwd=root, check=False)
        assert result.returncode == 0, f"{filename} is not ignored by Git"


def test_setup_form_csrf_rejects_mismatched_token(tmp_path):
    client = local_client(create_app(data_dir=tmp_path / "jarvis"))
    setup = client.get("/setup")
    response = client.post(
        "/setup",
        data={"password": "senha-local-segura-2026", "csrf_token": "token-de-outra-sessao"},
        follow_redirects=False,
    )
    assert response.status_code == 403
    assert not client.app.state.auth_store.auth_path.exists()


def test_same_site_form_submission_with_valid_csrf_is_allowed(tmp_path):
    client = local_client(create_app(data_dir=tmp_path / "jarvis"))
    setup = client.get("/setup")
    response = client.post(
        "/setup",
        data={"password": "senha-local-segura-2026", "csrf_token": csrf_from(setup)},
        headers={"sec-fetch-site": "same-site"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert client.app.state.auth_store.has_password()



def test_favicon_request_does_not_replace_setup_csrf_token(tmp_path):
    client = local_client(create_app(data_dir=tmp_path / "jarvis"))
    setup = client.get("/setup")
    original_token = csrf_from(setup)

    # Browsers request the favicon independently and follow redirects. It must
    # not be redirected to /setup, which would replace the session's CSRF token.
    favicon = client.get("/favicon.ico", follow_redirects=True)
    assert favicon.status_code == 204
    assert not favicon.history

    response = client.post(
        "/setup",
        data={"password": "senha-local-segura-2026", "csrf_token": original_token},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert client.app.state.auth_store.has_password()

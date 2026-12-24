from pathlib import Path

from fastapi.testclient import TestClient

from jarvis.main import create_app
from jarvis.projects import ProjectActionExecutor, ProjectService
from jarvis.providers.fake import FakeModelProvider
from tests.test_conversation import configure, create_password, csrf_token


class FakeExecutor:
    def __init__(self):
        self.calls = []

    def execute(self, tool, target):
        self.calls.append((tool, dict(target)))
        return {"ok": True}


def ready_client(tmp_path, *, service=None, executor=None, model=None):
    data = tmp_path / "data"
    projects = tmp_path / "projects"
    obsidian = tmp_path / "obsidian"
    projects.mkdir()
    obsidian.mkdir()
    app = create_app(data_dir=data, model_provider=model or FakeModelProvider('{}'), action_executor=executor)
    if service is not None:
        app.state.project_service = service
        if executor is None:
            app.state.action_confirmation_service._executor = ProjectActionExecutor(service)
    client = TestClient(app, base_url="http://127.0.0.1")
    create_password(client)
    configure(client, projects, obsidian)
    return client, projects


def post(client, path, payload):
    return client.post(path, json=payload, headers={"x-csrf-token": csrf_token(client)})


def test_search_is_recursive_and_reports_ambiguous_name_with_paths(tmp_path):
    client, root = ready_client(tmp_path)
    (root / "one" / "Same").mkdir(parents=True)
    (root / "two" / "Same").mkdir(parents=True)
    response = post(client, "/api/projects/search", {"name": "Same"})
    assert response.status_code == 200
    assert [Path(item["path"]).relative_to(root).as_posix() for item in response.json()["matches"]] == ["one/Same", "two/Same"]


def test_open_request_requires_unique_project_and_confirmation(tmp_path):
    client, root = ready_client(tmp_path, executor=FakeExecutor())
    first, second = root / "one" / "Same", root / "two" / "Same"
    first.mkdir(parents=True)
    second.mkdir(parents=True)
    selected = post(client, "/api/projects/open", {"name": "Same", "path": str(first)})
    assert selected.status_code == 200
    assert selected.json()["pending_action"]["target"] == {"project_path": str(first.resolve())}
    assert client.get("/api/conversation/pending").json()["pending_action"] == selected.json()["pending_action"]
    mismatch = post(client, "/api/projects/open", {"name": "Different", "path": str(second)})
    assert mismatch.status_code == 400



def test_symlink_escape_is_neither_searchable_nor_openable(tmp_path):
    client, root = ready_client(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "Secret").mkdir()
    (root / "escape").symlink_to(outside, target_is_directory=True)
    search = post(client, "/api/projects/search", {"name": "Secret"})
    assert search.status_code == 200
    assert search.json()["matches"] == []
    opened = post(client, "/api/projects/open", {"name": "Secret", "path": str(outside / "Secret")})
    assert opened.status_code == 400

    traversal = post(client, "/api/projects/open", {"name": "Secret", "path": str(root / ".." / "outside" / "Secret")})
    assert traversal.status_code == 400


def test_confirm_opens_only_after_approval_with_fake_editor(tmp_path):
    calls = []
    service = ProjectService(lambda: tmp_path / "projects", editor_launcher=lambda editor, project: calls.append((editor, project)))
    service.find_editor = lambda: "code"
    fake = FakeExecutor()
    client, root = ready_client(tmp_path, service=service, executor=ProjectActionExecutor(service, fake))
    project = root / "Only"
    project.mkdir()
    response = post(client, "/api/projects/open", {"name": "Only", "path": str(project)})
    assert response.status_code == 200
    action = response.json()["pending_action"]
    assert calls == []
    confirmed = post(client, "/api/conversation/confirmation", {"action_id": action["id"], "decision": "confirm"})
    assert confirmed.status_code == 200
    assert calls == [("code", project.resolve())]


def test_missing_editor_returns_clear_error_on_confirmation(tmp_path):
    service = ProjectService(lambda: tmp_path / "projects")
    service.find_editor = lambda: None
    client, root = ready_client(tmp_path, service=service)
    project = root / "Only"
    project.mkdir()
    action = post(client, "/api/projects/open", {"name": "Only", "path": str(project)}).json()["pending_action"]
    response = post(client, "/api/conversation/confirmation", {"action_id": action["id"], "decision": "confirm"})
    assert response.status_code == 503
    assert "VS Code ou Antigravity" in response.json()["detail"]


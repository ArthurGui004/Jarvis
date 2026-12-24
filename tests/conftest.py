import pytest
from pathlib import Path
from fastapi.testclient import TestClient
from jarvis.main import create_app

@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    return TestClient(create_app(data_dir=tmp_path / "jarvis"), base_url="http://127.0.0.1")

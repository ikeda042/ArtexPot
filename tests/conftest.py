import pytest
from fastapi.testclient import TestClient

from artexpot.app import create_app
from artexpot.storage import Store


@pytest.fixture(autouse=True)
def local_defaults(monkeypatch):
    for name in [
        "DB_HOST",
        "DB_PASSWORD_FILE",
        "RETENTION_DAYS",
        "ARTEXPOT_HOST",
        "BEHIND_TRAEFIK",
        "ISSUE_AFTER",
        "DELAY_STEP_MS",
        "MAX_DELAY_MS",
    ]:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("MAX_DELAY_MS", "0")


@pytest.fixture
def client():
    with TestClient(create_app()) as client:
        yield client


@pytest.fixture
def store():
    storage = Store(memory=True)
    storage.initialize(7)
    yield storage
    storage.engine.dispose()

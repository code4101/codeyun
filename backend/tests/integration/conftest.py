import pytest
import sys
import os
import shutil
import tempfile
from unittest.mock import patch, MagicMock
from fastapi.testclient import TestClient
from sqlmodel import SQLModel, create_engine, Session
from sqlalchemy.pool import StaticPool
from datetime import datetime

# Ensure project root is in sys.path
project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

os.environ["CODEYUN_ENV"] = "test"
os.environ["CODEYUN_LOAD_DOTENV"] = "0"
TEST_DATA_DIR = tempfile.mkdtemp(prefix="codeyun-pytest-data-")
os.environ["CODEYUN_DATA_DIR"] = TEST_DATA_DIR
os.environ["CODEYUN_MACHINE_STATE_DIR"] = os.path.join(TEST_DATA_DIR, "machine-state")
os.environ["KQ_DATABASE_PATH"] = os.path.join(TEST_DATA_DIR, "attendance.sqlite3")
os.environ["KQ_RESOURCE_CACHE_ROOT"] = os.path.join(TEST_DATA_DIR, "attendance-resource-cache")

from backend.app import app
from backend.db import get_session
from backend.models import User
from backend.core.devices.device import device_manager
from backend.core.access.auth import get_current_user_from_token, get_optional_current_user_from_token


def _discard_duplicate_named_indexes():
    """Normalize metadata after plugin discovery and pytest collect the same model."""

    seen_indexes = set()
    for table in SQLModel.metadata.tables.values():
        for index in list(table.indexes):
            if not index.name or index.name not in seen_indexes:
                if index.name:
                    seen_indexes.add(index.name)
                continue
            table.indexes.discard(index)


# Use in-memory SQLite for tests
@pytest.fixture(name="engine")
def fixture_engine():
    _discard_duplicate_named_indexes()
    engine = create_engine(
        "sqlite://", 
        connect_args={"check_same_thread": False}, 
        poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    yield engine
    SQLModel.metadata.drop_all(engine)

@pytest.fixture(name="session")
def fixture_session(engine):
    with Session(engine) as session:
        yield session

@pytest.fixture(name="client")
def fixture_client(session, monkeypatch):
    # Services opening their own sessions must use the same isolated database
    # as request dependencies, even when no optional plugin initializes tables.
    import backend.db
    monkeypatch.setattr(backend.db, "engine", session.get_bind())
    def get_session_override():
        return session
    
    app.dependency_overrides[get_session] = get_session_override
    client = TestClient(app)
    yield client
    app.dependency_overrides.clear()

@pytest.fixture(name="test_device")
def fixture_test_device(session):
    # Prepare test data
    device_id = "test-device-local"
    token = "test-token-123"
    
    # Mock config instead of DB
    with patch("socket.gethostname", return_value="Test Local Device"), \
         patch(
             "backend.core.devices.device._load_machine_identity",
             return_value={
                 "device_id": device_id,
                 "device_identity_version": 2,
                 "device_identity_source": "test",
             },
         ), \
         patch("backend.core.devices.device._save_machine_identity"), \
         patch("backend.core.devices.device.get_device_token", return_value=token), \
         patch("backend.core.devices.device.get_device_id", return_value=device_id), \
         patch("backend.api.routes.devices.device.get_device_id", return_value=device_id), \
         patch("backend.api.routes.devices.device_entries.get_device_id", return_value=device_id), \
         patch("backend.api.routes.devices.device_control.get_device_id", return_value=device_id):
        
        # Reload device manager to pick up the test device from mocked config
        device_manager.devices = {}
        device_manager.load()
        
        yield {"id": device_id, "token": token}
        
        # Cleanup
        device_manager.devices = {}

@pytest.fixture(name="auth_user")
def fixture_auth_user(session, client):
    # Create a test user
    user = User(
        username="testuser", 
        email="test@example.com", 
        hashed_password="pw",
        is_active=True
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    
    # Override dependency
    app.dependency_overrides[get_current_user_from_token] = lambda: user
    app.dependency_overrides[get_optional_current_user_from_token] = lambda: user
    
    yield user
    
    # Cleanup is handled by app.dependency_overrides.clear() in client fixture 
    # if we rely on client fixture clearing it. 
    # But since client fixture runs before/after this, we should clear it here too to be safe.
    if get_current_user_from_token in app.dependency_overrides:
        del app.dependency_overrides[get_current_user_from_token]
    if get_optional_current_user_from_token in app.dependency_overrides:
        del app.dependency_overrides[get_optional_current_user_from_token]


@pytest.fixture
def local_device_entry_id(client, auth_user, test_device, monkeypatch) -> str:
    """Register an owned device during setup, then run the test as its regular account."""
    payload = {"mode": "local", "token": test_device["token"], "alias": "当前机器"}
    assert client.post("/api/devices/add", json=payload).status_code == 403
    setup_user = auth_user.model_copy(update={"is_superuser": True})
    with monkeypatch.context() as setup:
        setup.setattr("backend.api.routes.devices.device.get_device_token", lambda: test_device["token"])
        setup.setitem(client.app.dependency_overrides, get_current_user_from_token, lambda: setup_user)
        response = client.post("/api/devices/add", json=payload)
        assert response.status_code == 200, response.text

    entry_id = response.json()["id"]
    assert not auth_user.is_superuser
    assert client.get(f"/api/devices/{entry_id}/token").status_code == 403
    return entry_id


@pytest.fixture(scope="session", autouse=True)
def cleanup_test_data_dir():
    yield
    shutil.rmtree(TEST_DATA_DIR, ignore_errors=True)

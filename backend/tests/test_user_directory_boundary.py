"""Public account lookup is shared by HTTP and preparation without route imports."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine

from backend.api.routes.access import auth
from backend.core.access import user_directory
from backend.models import User


@pytest.fixture
def directory():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    User.__table__.create(engine)
    with Session(engine) as session:
        owner = User(username="owner", nickname="主人", hashed_password="synthetic-secret")
        session.add_all([owner,
            User(username="alpha", nickname="搜索", hashed_password="synthetic-secret"),
            User(username="beta", nickname=None, hashed_password="synthetic-secret"),
            User(username="disabled", nickname="搜索", hashed_password="synthetic-secret", is_active=False)])
        session.commit(); session.refresh(owner)
        yield session, owner
    engine.dispose()


def test_core_search_order_limit_defaults_and_public_shape(directory):
    session, owner = directory
    result = user_directory.list_account_user_options(session=session, current_user=owner)
    assert [u.username for u in result.users] == ["alpha", "beta"]
    assert result.users[1].nickname == ""
    assert all(set(u.model_dump()) == {"id", "username", "nickname"} for u in result.users)
    assert "synthetic-secret" not in result.model_dump_json()
    result = user_directory.list_account_user_options(session=session, current_user=owner, q=" 搜索 ", limit=1)
    assert [u.username for u in result.users] == ["alpha"]
    assert not user_directory.list_account_user_options(session=session, current_user=owner, q="missing").users


def test_http_preserves_auth_and_query_validation(directory):
    session, owner = directory
    app = FastAPI(); app.include_router(auth.router, prefix="/auth")
    app.dependency_overrides[auth.get_session] = lambda: session
    app.dependency_overrides[auth.get_current_active_user] = lambda: owner
    with TestClient(app) as client:
        response = client.get("/auth/user-options", params={"q": "搜索", "limit": 1})
        assert response.status_code == 200 and response.json()["users"][0]["username"] == "alpha"
        for params in ({"q": "x" * 101}, {"limit": 0}, {"limit": 101}):
            assert client.get("/auth/user-options", params=params).status_code == 422
        def denied():
            raise HTTPException(401, "synthetic")
        app.dependency_overrides[auth.get_current_active_user] = denied
        assert client.get("/auth/user-options").status_code == 401


def test_query_failure_propagates_then_recovers(directory):
    session, owner = directory
    class FailingSession:
        def exec(self, statement):
            raise RuntimeError("synthetic storage unavailable")
    with pytest.raises(RuntimeError, match="storage unavailable"):
        user_directory.list_account_user_options(session=FailingSession(), current_user=owner)
    assert user_directory.list_account_user_options(session=session, current_user=owner).users


def test_script_imports_do_not_load_http_or_start_work(tmp_path):
    script = '''
import importlib.abc,sys,threading,subprocess,runpy
from unittest.mock import patch
class Guard(importlib.abc.MetaPathFinder):
 def find_spec(self,fullname,path=None,target=None):
  if fullname=='backend.api' or fullname.startswith('backend.api.'):raise AssertionError(fullname)
sys.meta_path.insert(0,Guard())
with patch.object(threading.Thread,'start',side_effect=AssertionError('thread')),patch.object(subprocess,'Popen',side_effect=AssertionError('process')):
 from sqlalchemy.engine import Engine
 with patch.object(Engine,'connect',side_effect=AssertionError('database connection')):
  from backend.core.access.user_directory import list_account_user_options
  runpy.run_path('scripts/notes/migrate_note_inline_images.py',run_name='import_only')
  runpy.run_path('scripts/notes/note_preparation.py',run_name='import_only')
'''
    result = subprocess.run([sys.executable, "-c", script], cwd=Path(__file__).resolve().parents[2],
        env={**os.environ, "CODEYUN_DATA_DIR": str(tmp_path / "data"), "CODEYUN_MACHINE_STATE_DIR": str(tmp_path / "machine"),
             "CODEYUN_ENV": "test", "CODEYUN_LOAD_DOTENV": "0"}, capture_output=True, text=True, timeout=40,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert result.returncode == 0, result.stdout + result.stderr

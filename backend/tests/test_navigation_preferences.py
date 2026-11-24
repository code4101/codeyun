from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.routes.access.auth import router
from backend.core.access.auth import get_current_active_user
from backend.core.access import navigation_preferences
from backend.models import User


def test_personal_navigation_settings_are_isolated_and_merge_each_change(tmp_path, monkeypatch):
    monkeypatch.setattr(navigation_preferences, "get_settings", lambda: SimpleNamespace(data_dir=tmp_path))
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    url = "/me/navigation-preferences"
    assert client.get(url).status_code == 401
    owner = 1
    app.dependency_overrides[get_current_active_user] = lambda: User(id=owner, username="owner", hashed_password="")

    def change(key, title, hidden=True):
        return client.patch(url, json={"key": key, "title": title, "hidden": hidden})

    assert change("path:/cluster/lingnet", "灵网").json() == {"path:/cluster/lingnet": "灵网"}
    assert change("node:tools", "综合工具").status_code == 200
    assert change("path:/system/my-account", "我的账号").status_code == 422
    owner = 2
    assert client.get(url).json() == {}
    assert change("node:tools", "综合工具").status_code == 200
    owner = 1
    assert change("node:tools", "综合工具", False).json() == {"path:/cluster/lingnet": "灵网"}
    owner = 2
    assert client.get(url).json() == {"node:tools": "综合工具"}

"""音乐工具：页面与读取公开，上传、URL 导入、本机任务和修改需要登录。"""
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.routes.music import music_tools


def test_music_tool_writes_require_login_and_reads_stay_public(monkeypatch, tmp_path):
    monkeypatch.setattr(music_tools.service, "_storage_root", lambda: tmp_path)
    app = FastAPI()
    app.include_router(music_tools.router, prefix='/api/music-tools')
    client = TestClient(app)
    assert client.get('/api/music-tools/info').status_code == 200
    writes = [route for route in music_tools.router.routes if {'POST', 'PATCH'} & set(route.methods)]
    assert len(writes) == 8
    for route in writes:
        assert music_tools.SIGNED_IN[0] in route.dependencies, route.path
    assert client.post('/api/music-tools/multitrack-import-url', json={'url': 'http://127.0.0.1/x.zip'}).status_code == 401
    assert client.post('/api/music-tools/tasks/x/cancel').status_code == 401

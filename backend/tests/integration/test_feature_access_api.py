import json
from types import SimpleNamespace

from backend.app import app
from backend.core.access.auth import get_current_active_superuser
from backend.core.access import feature_access as feature_access_module
from backend.core.settings import get_settings
from backend.models import User


EXPECTED_DEFAULT_ANONYMOUS_KEYS = {
    "fanxiu-shared-game",
    "tools.body-map",
    "notes.preparation",
    # Account data is an authenticated self-service page; admin siblings retain
    # their own deny defaults and superuser checks.
    "admin-tools",
    "admin.account-data",
    "home",
    "tools",
    "tools.password-generator",
    "tools.image-browser",
    "tools.interface-patterns",
    "tools.color-tools",
    "tools.music-tools",
    "tools.open-score-study",
    "tools.vault",
    "attendance-tools",
    "attendance.wjx-feedback",
    "game-tools",
    "fanxiu",
    "fanxiu.calculator",
    "fanxiu.draw-calc",
    "fanxiu.discount",
    "fanxiu.lottery-model",
    "fanxiu.activity-list",
    "fanxiu.activity-list.kunlun-secret",
    "fanxiu.schedule",
    "fanxiu.activity-list.divine-resource",
    "fanxiu.activity-list.qiji-zhumo",
    "fanxiu.activity-list.xianzhou-marathon",
    "fanxiu.wiki",
    "fanxiu.inventory",
    "fanxiu.inventory.wardrobe-hall",
    "fanxiu.inventory.spirit-beast-hall",
    "fanxiu.inventory.magic-treasure-hall",
    "fanxiu.inventory.magic-treasure-formations",
    "fanxiu.inventory.spirit-artifact-hall",
    "fanxiu.labelme",
    "fanxiu.recharge",
    "fanxiu.cuijian-trial",
    "mystia.wiki",
    "dsp.calculator",
    "magic-craft",
    "magic-craft.xor-matrix",
    "note-tools",
    "notes.center",
    "notes.chat-data",
    "plugins.project-graph",
    "fanxiu.inventory.gongfa-atlas",
    "fanxiu.xianqiao",
    "guigubahuang",
    "guigubahuang.guide",
    "guixu",
    "guixu.wuxing-dan",
    "guixu.jubaopen-econ",
    "guixu.crit-order",
    "guixu.realm-cap",
    "pokemon-tcg.catalog",
    "tools.globe",
    "tools.units",
    "tools.web-outline",
    "volcano-princess",
    "volcano-princess.audio",
    "volcano-princess.theater",
    "zaohua",
    "zaohua.alchemy",
    "zaohua.furnaces",
    "zaohua.grades",
    "zaohua.herbs",
    "zaohua.pasture",
}


def _override_superuser():
    admin_user = User(
        id=999,
        username="admin",
        hashed_password="pw",
        is_active=True,
        is_superuser=True,
    )
    app.dependency_overrides[get_current_active_superuser] = lambda: admin_user
    return admin_user


def test_access_context_anonymous_uses_registry_defaults(client):
    response = client.get("/api/access/context")

    assert response.status_code == 200
    payload = response.json()
    flat_items = payload["flat_items"]

    assert payload["subject"] == {
        "kind": "anonymous",
        "is_authenticated": False,
        "is_superuser": False,
        "user_id": None,
        "username": None,
    }
    assert set(payload["overrides"]) == EXPECTED_DEFAULT_ANONYMOUS_KEYS
    assert set(payload["overrides"].values()) == {"allow"}
    assert flat_items["home"]["effective_value"] is True
    assert flat_items["author-contact"]["effective_value"] is False
    assert flat_items["tools.password-generator"]["effective_value"] is True
    assert flat_items["tools.ai-chat"]["effective_value"] is False
    assert flat_items["fanxiu.calculator"]["effective_value"] is True
    assert flat_items["fanxiu.data-annotation"]["effective_value"] is False
    assert flat_items["notes.center"]["effective_value"] is True
    assert flat_items["cluster.tasks"]["effective_value"] is False
    assert flat_items["admin.accounts"]["effective_value"] is False
    assert set(payload["effective_keys"]) == EXPECTED_DEFAULT_ANONYMOUS_KEYS
    assert "admin.accounts" not in payload["effective_keys"]


def test_access_context_user_inherits_anonymous_defaults(client, auth_user):
    response = client.get("/api/access/context")

    assert response.status_code == 200
    payload = response.json()
    flat_items = payload["flat_items"]

    assert payload["subject"]["kind"] == "user"
    assert payload["subject"]["user_id"] == auth_user.id
    assert flat_items["home"]["effective_value"] is True
    assert flat_items["home"]["source"] == "inherit_anonymous"
    assert flat_items["tools.password-generator"]["effective_value"] is True
    assert flat_items["tools.ai-chat"]["effective_value"] is False
    assert flat_items["fanxiu.calculator"]["effective_value"] is True
    assert flat_items["fanxiu.data-annotation"]["effective_value"] is False
    assert flat_items["cluster-tools"]["effective_value"] is False
    assert flat_items["cluster-tools"]["source"] == "inherit_anonymous"
    assert flat_items["cluster.tasks"]["effective_value"] is False
    assert flat_items["cluster.tasks"]["source"] == "ancestor_denied"
    assert set(payload["effective_keys"]) == EXPECTED_DEFAULT_ANONYMOUS_KEYS


def test_admin_feature_access_parent_edit_preserves_descendant_configuration(client):
    _override_superuser()
    try:
        response = client.put(
            "/api/admin/feature-access/subjects/anonymous",
            json={
                "overrides": {
                    "note-tools": "deny",
                }
            },
        )
    finally:
        app.dependency_overrides.pop(get_current_active_superuser, None)

    assert response.status_code == 200
    payload = response.json()
    flat_items = payload["flat_items"]

    assert payload["overrides"]["note-tools"] == "deny"
    assert "notes.center" not in payload["overrides"]
    assert flat_items["note-tools"]["local_decision"] == "deny"
    assert flat_items["note-tools"]["effective_value"] is False
    assert flat_items["notes.center"]["local_decision"] == "inherit"
    assert flat_items["notes.center"]["configured_decision"] == "allow"
    assert flat_items["notes.center"]["effective_value"] is False
    assert flat_items["notes.center"]["source"] == "ancestor_denied"
    assert "notes.center" not in payload["effective_keys"]


def test_admin_feature_access_child_edit_preserves_ancestor_configuration(client, session):
    member = User(
        username="member",
        hashed_password="pw",
        is_active=True,
        is_superuser=False,
    )
    session.add(member)
    session.commit()
    session.refresh(member)

    _override_superuser()
    try:
        response = client.put(
            f"/api/admin/feature-access/subjects/users/{member.id}",
            json={
                "overrides": {
                    "cluster.files": "allow",
                }
            },
        )
    finally:
        app.dependency_overrides.pop(get_current_active_superuser, None)

    assert response.status_code == 200
    payload = response.json()
    flat_items = payload["flat_items"]

    assert payload["overrides"] == {
        "cluster.files": "allow",
    }
    assert flat_items["cluster-tools"]["local_decision"] == "inherit"
    assert flat_items["cluster-tools"]["effective_value"] is False
    assert flat_items["cluster.files"]["local_decision"] == "allow"
    assert flat_items["cluster.files"]["effective_value"] is False
    assert flat_items["cluster.files"]["configured_decision"] == "allow"
    assert "cluster.files" not in payload["effective_keys"]


def test_admin_feature_access_user_deny_parent_preserves_child_setting(client, session):
    member = User(
        username="member-cascade",
        hashed_password="pw",
        is_active=True,
        is_superuser=False,
    )
    session.add(member)
    session.commit()
    session.refresh(member)

    _override_superuser()
    try:
        open_response = client.put(
            f"/api/admin/feature-access/subjects/users/{member.id}",
            json={
                "overrides": {
                    "cluster.files": "allow",
                }
            },
        )
        close_response = client.put(
            f"/api/admin/feature-access/subjects/users/{member.id}",
            json={
                "overrides": {
                    "cluster-tools": "deny",
                    "cluster.files": "allow",
                }
            },
        )
    finally:
        app.dependency_overrides.pop(get_current_active_superuser, None)

    assert open_response.status_code == 200
    assert close_response.status_code == 200

    payload = close_response.json()
    flat_items = payload["flat_items"]

    assert payload["overrides"]["cluster-tools"] == "deny"
    assert payload["overrides"]["cluster.files"] == "allow"
    assert flat_items["cluster-tools"]["local_decision"] == "deny"
    assert flat_items["cluster-tools"]["effective_value"] is False
    assert flat_items["cluster.files"]["local_decision"] == "allow"
    assert flat_items["cluster.files"]["effective_value"] is False
    assert "cluster.files" not in payload["effective_keys"]


def test_admin_feature_access_superuser_can_disable_and_restore_features(client, session):
    member = User(
        username="super-member",
        hashed_password="pw",
        is_active=True,
        is_superuser=True,
    )
    session.add(member)
    session.commit()
    session.refresh(member)

    _override_superuser()
    try:
        response = client.put(
            f"/api/admin/feature-access/subjects/users/{member.id}",
            json={
                "overrides": {
                    "cluster-tools": "deny",
                }
            },
        )
        assert response.status_code == 200
        items = response.json()['flat_items']
        assert items['cluster-tools']['effective_value'] is False
        assert items['cluster.tasks']['effective_value'] is False
        assert items['home']['effective_value'] is True
        assert items['home']['source'] == 'superuser'
        restored = client.put(
            f"/api/admin/feature-access/subjects/users/{member.id}", json={'overrides': {}})
        assert restored.status_code == 200
        assert restored.json()['flat_items']['cluster.tasks']['effective_value'] is True
    finally:
        app.dependency_overrides.pop(get_current_active_superuser, None)


def test_feature_access_denied_note_api_returns_403(client):
    _override_superuser()
    try:
        update_response = client.put(
            "/api/admin/feature-access/subjects/anonymous",
            json={
                "overrides": {
                    "note-tools": "deny",
                }
            },
        )
    finally:
        app.dependency_overrides.pop(get_current_active_superuser, None)

    assert update_response.status_code == 200

    response = client.post(
        "/api/notes/query",
        json={
            "scope": {"mode": "all"},
            "rules": [],
            "order_by": "updated_at",
            "order_desc": True,
            "limit": 10,
            "include_edges": False,
        },
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "当前账号无权访问该功能"


def test_paper_research_anonymous_requests_require_access(client):
    for path in ('papers', 'authors', 'authors/hao-zhu'):
        assert client.get(f'/api/paper-research/{path}').status_code in (401, 403)


def test_paper_author_list_and_detail_share_feature_access(client, auth_user):
    _override_superuser()
    subject = f'/api/admin/feature-access/subjects/users/{auth_user.id}'
    directory = '/api/paper-research/authors'
    try:
        granted = client.put(subject, json={'overrides': {'paper-research': 'allow', 'paper-research.papers': 'allow'}})
        assert granted.status_code == 200
        listed = client.get(directory, params={'limit': 1})
        assert listed.status_code == 200
        identity = listed.json()['items'][0]['id']
        detail = client.get(f'{directory}/{identity}')
        assert detail.status_code == 200
        assert detail.json()['id'] == identity

        denied = client.put(subject, json={'overrides': {'paper-research': 'allow', 'paper-research.papers': 'deny'}})
        assert denied.status_code == 200
        assert client.get(directory).status_code == 403
        assert client.get(f'{directory}/{identity}').status_code == 403
    finally:
        app.dependency_overrides.pop(get_current_active_superuser, None)


def test_digital_footprint_is_private_and_validates_host_report(client, auth_user, tmp_path):
    report = tmp_path / 'digital-footprint' / 'report.json'
    report.parent.mkdir()
    payload = {
        'seedIdentifiers': [{'id': 'fixture', 'kind': '账号', 'value': '合成值', 'sensitivity': 'low', 'uniqueness': 'weak'}],
        'timelineNodes': [], 'collectionAdapters': [], 'findings': [],
        'derivedBirthYear': {'from': 1990, 'to': 1994, 'basis': '合成依据'},
    }
    path = '/api/digital-footprint'
    app.dependency_overrides[get_settings] = lambda: SimpleNamespace(data_dir=tmp_path)
    _override_superuser()
    try:
        assert client.get(path).status_code == 403
        subject = f'/api/admin/feature-access/subjects/users/{auth_user.id}'
        granted = client.put(subject, json={'overrides': {'note-tools': 'allow', 'notes.digital-footprint': 'allow'}})
        assert granted.status_code == 200
        assert client.get(path).status_code == 404
        report.write_text('{"seedIdentifiers": "malformed report"}', encoding='utf-8')
        invalid = client.get(path)
        assert invalid.status_code == 503
        assert 'malformed report' not in invalid.text
        report.write_text(json.dumps(payload), encoding='utf-8')
        r = client.get(path)
        assert r.status_code == 200
        assert r.headers['cache-control'] == 'private, no-store'
        assert r.json() == payload
    finally:
        app.dependency_overrides.pop(get_settings, None)
        app.dependency_overrides.pop(get_current_active_superuser, None)


def test_digital_footprint_requires_login(client):
    assert client.get('/api/digital-footprint').status_code == 401


def test_github_projects_feature_gate_covers_reads_and_writes(client, auth_user):
    path = '/api/github-projects'
    project = {'github_repo_id': 123, 'full_name': 'fixture/project'}
    _override_superuser()
    try:
        subject = f'/api/admin/feature-access/subjects/users/{auth_user.id}'
        assert client.get(path).status_code == 403
        granted = client.put(subject, json={'overrides': {'note-tools': 'allow', 'notes.github-projects': 'allow'}})
        assert granted.status_code == 200
        created = client.post(f'{path}/upsert', json=project)
        assert created.status_code == 200
        detail = f"{path}/{created.json()['item']['id']}"
        assert client.get(path).status_code == 200
        assert client.get(detail).status_code == 200
        assert client.patch(detail, json={'analysis_note': 'allowed'}).status_code == 200

        policy = client.put(subject, json={'overrides': {'note-tools': 'allow', 'notes.github-projects': 'deny'}})
        assert policy.status_code == 200
        assert client.get(path).status_code == 403
        assert client.get(detail).status_code == 403
        assert client.post(f'{path}/upsert', json=project).status_code == 403
        assert client.patch(detail, json={'analysis_note': 'denied'}).status_code == 403
    finally:
        app.dependency_overrides.pop(get_current_active_superuser, None)


def test_feature_access_denied_fanxiu_api_returns_403(client):
    _override_superuser()
    try:
        update_response = client.put(
            "/api/admin/feature-access/subjects/anonymous",
            json={
                "overrides": {
                    "fanxiu": "deny",
                }
            },
        )
    finally:
        app.dependency_overrides.pop(get_current_active_superuser, None)

    assert update_response.status_code == 200

    response = client.get("/api/fanxiu/kernel-scheduler/status")

    assert response.status_code == 403
    assert response.json()["detail"] == "当前账号无权访问该功能"


def test_volcano_catalog_and_media_check_feature_access_before_projection(client, monkeypatch):
    from backend.core.runtime import volcano_catalog_projection as volcano

    calls = []

    def project(port, path, query):
        calls.append(query['kind'])
        return {'protocol': 1, 'status': 200, 'body': {'kind': query['kind'], 'categories': []}}

    monkeypatch.setattr(volcano, '_managed', SimpleNamespace(port=12345))
    monkeypatch.setattr(volcano, 'local_node_json', project)
    monkeypatch.delenv('CODEYUN_VOLCANO_CATALOG_NODE_ENABLED', raising=False)
    prefix = '/api/volcano-princess'
    _override_superuser()
    try:
        path = '/api/admin/feature-access/subjects/anonymous'
        denied = client.put(path, json={'overrides': {'volcano-princess.audio': 'deny', 'volcano-princess.theater': 'deny'}})
        assert denied.status_code == 200
        for endpoint in ('/audio', '/audio/meta', '/audio/11', '/media/audio/11', '/theater', '/theater/images/stage'):
            assert client.get(prefix + endpoint).status_code == 403, endpoint
        assert not calls

        audio_only = client.put(path, json={'overrides': {'volcano-princess.audio': 'allow', 'volcano-princess.theater': 'deny'}})
        assert audio_only.status_code == 200
        assert client.get(prefix + '/audio/meta').json() == {'kind': 'audio_meta', 'categories': []}
        assert client.get(prefix + '/theater').status_code == 403
        assert calls == ['audio_meta']
    finally:
        app.dependency_overrides.pop(get_current_active_superuser, None)


def test_volcano_media_honors_authenticated_grant_when_guest_is_denied(client, auth_user, tmp_path, monkeypatch):
    from backend.core.access.auth import create_user_access_token, get_optional_current_user_from_token

    monkeypatch.setenv('VOLCANO_PRINCESS_REVERSE_ROOT', str(tmp_path))
    catalog = tmp_path / 'parsed_configs/audio_catalog/catalog.json'
    audio = tmp_path / 'media/audio/11.mp3'
    catalog.parent.mkdir(parents=True)
    audio.parent.mkdir(parents=True)
    catalog.write_text(json.dumps({'schema_version': 1, 'entries': [{'path_id': 11, 'media_path': 'media/audio/11.mp3'}]}), encoding='utf-8')
    audio.write_bytes(b'ID3data')
    app.dependency_overrides.pop(get_optional_current_user_from_token, None)
    _override_superuser()
    try:
        policy = '/api/admin/feature-access/subjects'
        assert client.put(f'{policy}/anonymous', json={'overrides': {'volcano-princess.audio': 'deny'}}).status_code == 200
        assert client.put(f'{policy}/users/{auth_user.id}', json={'overrides': {'volcano-princess.audio': 'allow'}}).status_code == 200
        endpoint = '/api/volcano-princess/media/audio/11'
        assert client.get(endpoint).status_code == 403
        token = create_user_access_token(auth_user)
        media = client.get(endpoint, headers={'Authorization': f'Bearer {token}', 'Range': 'bytes=0-2'})
        assert media.status_code == 206 and media.content == b'ID3'
        assert media.headers['cache-control'] == 'private, no-cache'
        assert 'authorization' in media.headers['vary'].lower()
    finally:
        app.dependency_overrides.pop(get_current_active_superuser, None)


def test_feature_access_registry_reloads_when_registry_file_changes(tmp_path, monkeypatch):
    registry_path = tmp_path / "permissionRegistry.json"
    registry_payload = {
        "version": 1,
        "nodes": [
            {
                "key": "attendance.orders",
                "title": "订单操作",
                "node_type": "feature",
                "sort_order": 10,
                "route_paths": ["/attendance/orders"],
                "menu_paths": ["/attendance/orders"],
                "api_scopes": ["attendance-tools.orders"],
                "default_anonymous_allow": False,
            }
        ],
    }
    registry_path.write_text(json.dumps(registry_payload, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(feature_access_module, "FEATURE_ACCESS_REGISTRY_PATH", registry_path)
    monkeypatch.setattr(feature_access_module, "iter_plugin_permission_registry_files", lambda: ())
    feature_access_module.clear_feature_access_registry_cache()

    initial_registry = feature_access_module.load_feature_access_registry()
    assert initial_registry.node_map["attendance.orders"].title == "订单操作"

    registry_payload["nodes"][0]["title"] = "订单"
    registry_path.write_text(json.dumps(registry_payload, ensure_ascii=False), encoding="utf-8")

    reloaded_registry = feature_access_module.load_feature_access_registry()
    assert reloaded_registry.node_map["attendance.orders"].title == "订单"


def test_explicit_apply_to_descendants_updates_full_subtree_only(client):
    _override_superuser()
    try:
        for decision in ("hidden", "deny", "allow"):
            response = client.put(
                "/api/admin/feature-access/subjects/anonymous",
                json={"overrides": {"note-tools": decision, "home": "hidden"},
                      "apply_to_descendants": "note-tools"},
            )
            assert response.status_code == 200
            payload = response.json()
            def check(item):
                assert item["configured_decision"] == decision
                for child in item["children"]:
                    check(child)
            check(next(item for item in payload["items"] if item["key"] == "note-tools"))
            assert payload["overrides"]["home"] == "hidden"
        invalid = client.put(
            "/api/admin/feature-access/subjects/anonymous",
            json={"overrides": {}, "apply_to_descendants": "unknown"},
        )
        assert invalid.status_code == 400
    finally:
        app.dependency_overrides.pop(get_current_active_superuser, None)

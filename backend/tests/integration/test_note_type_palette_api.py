import pytest

from backend.models import NoteNode


def test_note_type_palette_defaults_include_default_types(client, auth_user):
    response = client.get("/api/notes/category-palette")
    assert response.status_code == 200
    payload = response.json()
    keys = [item["key"] for item in payload["items"]]
    assert keys[:6] == ["uncategorized", "general", "project", "module", "task", "bug"]
    uncategorized = payload["items"][0]
    assert uncategorized["label"] == "未分类"
    assert uncategorized["color"] is None
    assert uncategorized["builtin"] is True


def test_note_type_palette_discovers_legacy_colors_and_persists_rename(client, session, auth_user):
    note = NoteNode(
        id="legacy-color-note",
        user_id=auth_user.id,
        title="Legacy Color",
        content="",
        node_type="note",
        note_types=[{"key": "note", "weight": 100}],
        color="#67c23a",
        created_at=1,
        updated_at=1,
        start_at=1,
    )
    session.add(note)
    session.commit()

    response = client.get("/api/notes/category-palette")
    assert response.status_code == 200
    payload = response.json()

    legacy_item = next(item for item in payload["items"] if item["key"] == "legacy_color_67c23a")
    assert legacy_item["label"] == "旧色67C23A"
    assert legacy_item["generated_from_color"] == "#67C23A"
    assert legacy_item["usage_count"] == 1

    update_response = client.put(
        "/api/notes/category-palette",
        json={
            "items": [
                {
                    "key": "legacy_color_67c23a",
                    "label": "考勤",
                    "color": "#67C23A",
                    "description": "考勤课程、问卷打卡与学员服务相关业务。",
                    "order": 2000,
                    "builtin": False,
                    "source": "legacy",
                    "generated_from_color": "#67C23A",
                }
            ]
        },
    )
    assert update_response.status_code == 200
    updated_item = next(item for item in update_response.json()["items"] if item["key"] == "legacy_color_67c23a")
    assert updated_item["label"] == "考勤"
    assert updated_item["description"] == "考勤课程、问卷打卡与学员服务相关业务。"

    reload_response = client.get("/api/notes/category-palette")
    assert reload_response.status_code == 200
    reloaded_item = next(item for item in reload_response.json()["items"] if item["key"] == "legacy_color_67c23a")
    assert reloaded_item["label"] == "考勤"
    assert reloaded_item["description"] == "考勤课程、问卷打卡与学员服务相关业务。"


def test_note_type_palette_usage_count_respects_type_weights(client, session, auth_user):
    note = NoteNode(
        id="weighted-type-note",
        user_id=auth_user.id,
        title="Weighted Type Note",
        content="",
        node_type="task",
        note_types=[
            {"key": "task", "weight": 100},
            {"key": "module", "weight": 50},
        ],
        created_at=1,
        updated_at=1,
        start_at=1,
    )
    session.add(note)
    session.commit()

    response = client.get("/api/notes/category-palette")
    assert response.status_code == 200
    payload = response.json()

    task_item = next(item for item in payload["items"] if item["key"] == "task")
    module_item = next(item for item in payload["items"] if item["key"] == "module")
    assert task_item["usage_count"] == 1
    assert module_item["usage_count"] == 0.5


def test_note_type_palette_hides_import_script_categories(client, session, auth_user):
    note = NoteNode(
        id="import-category-history-note",
        user_id=auth_user.id,
        title="Imported History",
        content="",
        node_type="note",
        note_categories=[{"key": "import_programming", "weight": 100}],
        primary_category="import_programming",
        created_at=1,
        updated_at=1,
        start_at=1,
    )
    session.add(note)
    session.commit()

    update_response = client.put(
        "/api/notes/category-palette",
        json={
            "items": [
                {
                    "key": "import_programming",
                    "label": "编程/技术",
                    "color": "#409EFF",
                    "order": 10,
                    "builtin": False,
                    "source": "import",
                },
                {
                    "key": "custom_codex",
                    "label": "CodeYun",
                    "color": "#67C23A",
                    "order": 20,
                    "builtin": False,
                    "source": "custom",
                },
            ]
        },
    )
    assert update_response.status_code == 200
    updated_items = {item["key"]: item for item in update_response.json()["items"]}
    assert "import_programming" not in updated_items
    assert updated_items["custom_codex"]["source"] == "custom"

    reload_response = client.get("/api/notes/category-palette")
    assert reload_response.status_code == 200
    reloaded_items = {item["key"]: item for item in reload_response.json()["items"]}
    assert "import_programming" not in reloaded_items
    assert reloaded_items["custom_codex"]["source"] == "custom"


def test_create_note_promotes_legacy_color_to_note_type(client, auth_user):
    response = client.post(
        "/api/notes/",
        json={
            "title": "Legacy Type Note",
            "content": "",
            "node_type": "note",
            "note_types": [],
            "color": "#67c23a",
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["node_type"] == "legacy_color_67c23a"
    assert payload["note_types"] == [{"key": "legacy_color_67c23a", "weight": 100}]
    assert payload["color"] == "#67C23A"


def test_create_note_backfills_new_taxonomy_fields(client, auth_user):
    response = client.post(
        "/api/notes/",
        json={
            "title": "Document Note",
            "content": "",
            "node_type": "doc",
            "note_types": [],
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["note_form"] == "document"
    assert payload["note_scene"] == "note"
    assert "lifecycle_stage" not in payload
    assert payload["primary_category"] == "general"
    assert payload["note_categories"] == [{"key": "general", "weight": 100}]


def test_create_note_normalizes_explicit_empty_category_to_uncategorized(client, auth_user):
    response = client.post(
        "/api/notes/",
        json={
            "title": "Empty Category Note",
            "content": "",
            "node_type": "note",
            "note_categories": [],
            "primary_category": None,
            "note_form": "note",
            "note_scene": "note",
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["note_categories"] == [{"key": "uncategorized", "weight": 100}]
    assert payload["primary_category"] == "uncategorized"
    assert payload["node_type"] == "uncategorized"


def test_update_note_form_preserves_uncategorized_default(client, auth_user):
    create_response = client.post(
        "/api/notes/",
        json={
            "title": "Empty Category Document",
            "content": "",
            "node_type": "note",
            "note_categories": [],
            "primary_category": None,
            "note_form": "note",
            "note_scene": "note",
        },
    )
    assert create_response.status_code == 200
    created = create_response.json()

    update_response = client.put(
        f"/api/notes/{created['id']}",
        json={
            "note_form": "document",
        },
    )
    assert update_response.status_code == 200
    payload = update_response.json()
    assert payload["note_form"] == "document"
    assert payload["note_categories"] == [{"key": "uncategorized", "weight": 100}]
    assert payload["primary_category"] == "uncategorized"


def test_legacy_mixed_uncategorized_can_be_read_and_replaced(client, session, auth_user):
    uncategorized = {"key": "uncategorized", "weight": 100}
    module = {"key": "module", "weight": 60}
    mixed = NoteNode(id="mixed-uncategorized", numeric_id=8815, user_id=auth_user.id, title="Mixed categories",
                     note_categories=[uncategorized, module], primary_category="uncategorized",
                     note_types=[uncategorized, module], node_type="uncategorized")
    session.add(mixed)
    session.commit()

    path = "/api/notes/8815"
    observed = client.get(path).json()
    assert observed["note_categories"] == [module]
    assert observed["primary_category"] == "module"
    items = {item["key"]: item for item in client.get("/api/notes/category-palette").json()["items"]}
    assert items["uncategorized"]["usage_count"] == 0
    assert items["module"]["usage_count"] == 0.6

    replacement = {"key": "project", "weight": 60}
    update = {"note_categories": [uncategorized, replacement], "primary_category": "project",
              "note_types": [replacement], "node_type": "project"}
    response = client.put(path, json={**update, "base_version": observed["version"],
                                      "expected_fields": {field: observed[field] for field in update}})
    assert response.status_code == 200, response.text
    assert response.json()["note_categories"] == [replacement]
    session.refresh(mixed)
    assert (mixed.note_categories, mixed.primary_category) == ([replacement], "project")


def test_update_note_title_preserves_uncategorized_default(client, auth_user):
    create_response = client.post(
        "/api/notes/",
        json={
            "title": "Empty Category Note",
            "content": "",
            "node_type": "note",
            "note_categories": [],
            "primary_category": None,
            "note_form": "note",
            "note_scene": "note",
        },
    )
    assert create_response.status_code == 200
    created = create_response.json()

    update_response = client.put(
        f"/api/notes/{created['id']}",
        json={
            "title": "Renamed Empty Category Note",
        },
    )
    assert update_response.status_code == 200
    payload = update_response.json()
    assert payload["title"] == "Renamed Empty Category Note"
    assert payload["note_categories"] == [{"key": "uncategorized", "weight": 100}]
    assert payload["primary_category"] == "uncategorized"


def test_note_type_palette_keeps_uncategorized_system_item(client, auth_user):
    response = client.put(
        "/api/notes/category-palette",
        json={
            "items": [
                {"key": "general", "label": "综合", "color": "#606266", "order": 0, "builtin": True, "source": "builtin"},
            ]
        },
    )
    assert response.status_code == 200
    items = {item["key"]: item for item in response.json()["items"]}
    assert items["uncategorized"]["label"] == "未分类"
    assert items["uncategorized"]["color"] is None

    delete_check = client.get("/api/notes/category-palette/uncategorized/can-delete")
    assert delete_check.status_code == 200
    assert delete_check.json()["can_delete"] is False

    merge_response = client.post(
        "/api/notes/category-palette/merge",
        json={"source_key": "uncategorized", "target_key": "general"},
    )
    assert merge_response.status_code == 400


def test_create_note_accepts_extended_note_forms(client, auth_user):
    response = client.post(
        "/api/notes/",
        json={
            "title": "Music Note",
            "content": "",
            "note_categories": [{"key": "general", "weight": 100}],
            "primary_category": "general",
            "note_form": "music",
            "note_scene": "note",
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["note_form"] == "music"
    assert payload["primary_category"] == "general"
    assert payload["note_categories"] == [{"key": "general", "weight": 100}]


def test_note_type_palette_cannot_delete_type_that_is_still_used(client, session, auth_user):
    note = NoteNode(
        id="note-using-task",
        user_id=auth_user.id,
        title="Task Note",
        content="",
        node_type="task",
        note_types=[{"key": "task", "weight": 100}],
        created_at=1,
        updated_at=1,
        start_at=1,
    )
    session.add(note)
    session.commit()

    response = client.put(
        "/api/notes/category-palette",
        json={
            "items": [
                {"key": "general", "label": "综合", "color": "#606266", "order": 0, "builtin": True, "source": "builtin"},
                {"key": "project", "label": "项目", "color": "#7B1FA2", "order": 10, "builtin": True, "source": "builtin"},
                {"key": "module", "label": "模块", "color": "#BA68C8", "order": 20, "builtin": True, "source": "builtin"},
                {"key": "bug", "label": "缺陷", "color": "#F56C6C", "order": 40, "builtin": True, "source": "builtin"},
            ]
        },
    )
    assert response.status_code == 400
    assert "task" in response.json()["detail"]


def test_note_type_palette_rejects_duplicate_labels(client, auth_user):
    response = client.put(
        "/api/notes/category-palette",
        json={
            "items": [
                {"key": "general", "label": "通用", "color": "#606266", "order": 0, "builtin": True, "source": "builtin"},
                {"key": "task", "label": "通用", "color": "#409EFF", "order": 10, "builtin": True, "source": "builtin"},
            ]
        },
    )
    assert response.status_code == 400
    assert "unique" in response.json()["detail"].lower()


def test_note_type_palette_merge_moves_existing_bindings(client, session, auth_user):
    note = NoteNode(
        id="note-merge-type",
        user_id=auth_user.id,
        title="Merge Type Note",
        content="",
        node_type="module",
        note_types=[
            {"key": "module", "weight": 50},
            {"key": "task", "weight": 40},
        ],
        created_at=1,
        updated_at=1,
        start_at=1,
    )
    session.add(note)
    session.commit()

    response = client.post(
        "/api/notes/category-palette/merge",
        json={"source_key": "module", "target_key": "task"},
    )
    assert response.status_code == 200
    payload = response.json()

    module_item = next(item for item in payload["items"] if item["key"] == "module")
    task_item = next(item for item in payload["items"] if item["key"] == "task")
    assert module_item["usage_count"] == 0
    assert task_item["usage_count"] == 0.9

    session.refresh(note)
    assert note.note_types == [{"key": "task", "weight": 90}]
    assert note.node_type == "task"


def test_note_type_palette_delete_check_short_circuits_by_key(client, session, auth_user):
    note = NoteNode(
        id="note-using-module",
        user_id=auth_user.id,
        title="Module Note",
        content="",
        node_type="module",
        note_types=[{"key": "module", "weight": 100}],
        created_at=1,
        updated_at=1,
        start_at=1,
    )
    session.add(note)
    session.commit()

    blocked = client.get("/api/notes/category-palette/module/can-delete")
    assert blocked.status_code == 200
    assert blocked.json()["can_delete"] is False

    free = client.get("/api/notes/category-palette/free-category/can-delete")
    assert free.status_code == 200
    assert free.json()["can_delete"] is True


def test_remove_virtual_category_detaches_active_and_trashed_notes(client, session, auth_user):
    key = "legacy_color_67c23a"
    anchor = {"key": "anchor:project", "weight": 60}
    virtual = {"key": key, "weight": 100}
    single = NoteNode(id="legacy-only", user_id=auth_user.id, title="原笔记", content="正文",
                      primary_category=key, note_categories=[virtual], color="#67C23A", version=5)
    mixed = NoteNode(id="legacy-mixed", user_id=auth_user.id, title="回收站笔记", deleted_at=10,
                     primary_category=key, note_categories=[virtual, anchor], version=3)
    session.add_all([single, mixed])
    session.commit()

    before = client.get("/api/notes/category-palette").json()["items"]
    assert any(item["key"] == key for item in before)
    response = client.delete(f"/api/notes/category-palette/{key}")
    assert response.status_code == 200, response.text
    assert not any(item["key"] == key for item in response.json()["items"])
    session.refresh(single)
    session.refresh(mixed)
    assert single.primary_category == "uncategorized"
    assert (single.title, single.content, single.deleted_at, single.version) == ("原笔记", "正文", None, 6)
    assert mixed.note_categories == [anchor]
    assert (mixed.primary_category, mixed.deleted_at, mixed.version) == ("anchor:project", 10, 4)

    # Older palette drafts and legacy color discovery must not revive it.
    stale_save = client.put("/api/notes/category-palette", json={"items": before})
    assert stale_save.status_code == 200, stale_save.text
    assert not any(item["key"] == key for item in stale_save.json()["items"])
    assert client.delete(f"/api/notes/category-palette/{key}").status_code == 200
    assert client.delete("/api/notes/category-palette/anchor:project").status_code == 400


def test_anchor_palette_refresh_replaces_old_placeholders_and_preserves_custom_color(client, session, auth_user):
    from backend.core.notes.anchor_category import ensure_anchor_category_palette, refresh_anchor_category_colors
    from backend.core.notes.semantics import build_note_category_palette_setting_key
    from backend.models import AppSetting

    owner = auth_user.id
    anchors = [
        NoteNode(id=key, user_id=owner, title=key, weight=2, custom_fields=fields)
        for key, fields in [
            ("old-gray", [["__anchor_rgb", "dict", {"r": 26, "g": 26, "b": 51}]]),
            ("custom", [["__anchor_rgb", "dict", {"r": 60, "g": 120, "b": 180}]]),
            ("pending", []),
        ]
    ]
    palette = AppSetting(key=build_note_category_palette_setting_key(owner), value={"items": [
        {"key": "anchor:old-gray", "label": "旧名", "color": "#606266", "order": 1},
        {"key": "anchor:custom", "label": "定制", "color": "#128451", "order": 2},
    ]})
    session.add_all([*anchors, palette])
    session.commit()
    assert refresh_anchor_category_colors(session.get_bind(), user_id=owner) == 1
    session.expire_all()
    ensure_anchor_category_palette(session, anchors[-1])
    session.commit()

    def get_colors():
        return {item["key"]: (item["color"], item["label"])
                for item in client.get("/api/notes/category-palette").json()["items"]}

    colors = get_colors()
    assert colors["anchor:old-gray"] == ("#262673", "old-gray")
    assert colors["anchor:custom"] == ("#128451", "custom")
    assert len(set(bytes.fromhex(colors["anchor:pending"][0][1:]))) > 1
    anchors[-1].custom_fields = [["__anchor_rgb", "dict", {"r": 191, "g": 38, "b": 26}]]
    ensure_anchor_category_palette(session, anchors[-1])
    session.commit()
    assert get_colors()["anchor:pending"][0] == "#BF261A"
    assert refresh_anchor_category_colors(session.get_bind(), user_id=owner) == 0


def test_anchor_category_follows_note_lifecycle(client, session, auth_user, monkeypatch):
    from backend.core.notes import anchor_category

    monkeypatch.setattr(anchor_category, "enqueue_anchor_color_generation", lambda *a: None)
    monkeypatch.setattr(anchor_category, "enqueue_anchor_sweep", lambda *a: None)
    monkeypatch.setattr(anchor_category, "enqueue_anchor_category_assign", lambda *a: None)
    a = NoteNode(id="duty-anchor", numeric_id=8811, user_id=auth_user.id, title="锚点原名", weight=2)
    key = f"anchor:{a.id}"
    child_fields = {"user_id": auth_user.id, "weight": 1, "note_categories": [{"key": key, "weight": 100}],
                    "primary_category": key}
    b = NoteNode(id="anchor-child-b", numeric_id=8812, title="保留关联", **child_fields)
    c = NoteNode(id="anchor-child-c", numeric_id=8813, title="手动替换", **child_fields)
    session.add_all([a, b, c])
    anchor_category.register_anchor_as_category(session, a)
    session.commit()

    def palette():
        return {item["key"]: item["label"] for item in client.get("/api/notes/category-palette").json()["items"]}

    def note(ref):
        response = client.get(f"/api/notes/{ref}")
        assert response.status_code == 200, response.text
        return response.json()

    def put(ref, **fields):
        response = client.put(f"/api/notes/{ref}", json=fields)
        assert response.status_code == 200, response.text

    put(8811, title="锚点新名")
    assert palette()[key] == "锚点新名"
    assert note(8812)["primary_category"] == key
    assert client.get(f"/api/notes/category-palette/{key}/can-delete").json() == {"can_delete": False}
    assert client.post("/api/notes/category-palette/merge", json={
        "source_key": key, "target_key": "uncategorized",
    }).status_code == 400

    response = client.put("/api/note-docs/8811", json={"weight": 1})
    assert response.status_code == 200, response.text
    assert key not in palette()
    assert note(8812)["primary_category"] == note(8813)["primary_category"] == "uncategorized"
    assert client.put("/api/notes/8813", json={"note_categories": [{"key": key, "weight": 100}]}).status_code == 409
    put(8813, note_categories=[{"key": "general", "weight": 100}])
    put(8812, title="改标题不清掉关联")
    response = client.post("/api/notes/batch-update", json={"ids": [8811], "patch": {"weight": 2}})
    assert response.status_code == 200, response.text
    assert palette()[key] == "锚点新名"
    assert note(8812)["primary_category"] == key
    assert note(8813)["primary_category"] == "general"

    put(8811, weight=0)
    assert client.delete("/api/notes/8811").status_code == 200
    assert client.post("/api/notes/8811/restore").status_code == 200
    put(8811, weight=2)
    assert key in palette()
    child = note(8812)
    assert child["primary_category"] == "uncategorized"
    assert not any(row[0] == anchor_category.DORMANT_ANCHORS_FIELD for row in child["custom_fields"])
    session.expire_all()
    monkeypatch.setattr(anchor_category, "_ask_qwen_match", lambda *_: pytest.fail("已清理的关联不能自动匹配回来"))
    assert anchor_category.assign_anchor_category_for_child(session, session.get(NoteNode, b.id)) is None
    session.rollback()

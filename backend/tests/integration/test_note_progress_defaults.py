import json

import pytest
from sqlalchemy import text
from sqlmodel import Session, create_engine

from backend.core.notes.progress import (
    get_completion_progress_expr,
    parse_note_progress,
    set_completion_progress_expr,
)
from backend.migrations.manager import v119_unify_note_progress_expression
from backend.migrations.note_progress import migrate_note_progress_expression


@pytest.mark.parametrize("expr,kind,ratio,discarded", [
    ("", "note", None, False),
    ("0", "todo", None, False),
    ("-0", "idea", None, False),
    ("笔记", "note", None, False),
    ("想法", "idea", None, False),
    ("待办x", "todo", None, True),
    ("1-1", "ratio", 0, False),
    ("-0%", "ratio", 0, False),
    ("3/5x", "ratio", 0.6, True),
    ("-60%x", "ratio", -0.6, True),
    ("250%", "ratio", 2.5, False),
    ("(150+50)%", "ratio", 2, False),
    ("-0x", "idea", None, True),
    ("x", "note", None, True),
    ("2x3", "invalid", None, False),
    ("2xx", "invalid", None, False),
])
def test_progress_expression(expr, kind, ratio, discarded):
    result = parse_note_progress(expr)
    assert (result.kind, result.ratio, result.discarded) == (kind, ratio, discarded)
    assert get_completion_progress_expr(set_completion_progress_expr([], expr)) == (expr or None)


@pytest.mark.parametrize("stage,before,after", [
    ("idea", None, None), ("todo", None, "-0"), ("doing", None, "0"),
    ("done", None, "100%"), ("predone", None, "100%"),
    ("delete", None, "x"), ("delete", "4/698", "4/698x"), ("done", "4/698", "4/698"),
    ("done", "0", "0%"), ("idea", "-0", "-0%"),
])
def test_legacy_progress_conversion(stage, before, after):
    assert migrate_note_progress_expression(stage, before) == after


def test_migration_writes_expression_and_keeps_other_note_data():
    engine = create_engine("sqlite://")
    with Session(engine) as session:
        session.execute(text("CREATE TABLE notenode (id INTEGER PRIMARY KEY, lifecycle_stage TEXT, node_status TEXT, custom_fields JSON, version INTEGER, updated_at REAL)"))
        session.execute(text("INSERT INTO notenode VALUES (1, 'delete', 'delete', :fields, 4, 10)"),
                        {"fields": json.dumps(set_completion_progress_expr([["source", "string", "daily"]], "3/5"))})
        v119_unify_note_progress_expression(session)
        row = session.execute(text("SELECT custom_fields, version, updated_at FROM notenode")).one()
        fields = json.loads(row[0])
        assert fields[0] == ["source", "string", "daily"]
        assert get_completion_progress_expr(fields) == "3/5x"
        assert row[1:] == (5, 10)


def test_progress_expression_round_trips_through_public_note_apis(client, auth_user):
    created = client.post("/api/notes/", json={"title": "Progress test", "completion_progress_expr": "-0x"})
    assert created.status_code == 200, created.text
    note = created.json()
    assert note["completion_progress_expr"] == "-0x"
    assert "lifecycle_stage" not in note and "node_status" not in note
    url = f"/api/note-docs/{note['id']}"
    updated = client.put(url, json={"completion_progress_expr": "-130%x", "base_version": note["version"]})
    assert updated.status_code == 200, updated.text
    fetched = client.get(url).json()
    assert (fetched["completion_progress_expr"], fetched["completion_progress"]) == ("-130%x", -1.3)
    rejected = client.put(url, json={"completion_progress_expr": "2x3"})
    assert rejected.status_code == 422
    assert client.get(url).json()["completion_progress_expr"] == "-130%x"


@pytest.mark.parametrize("expr", ["笔记", "想法", "待办", "4/178"])
def test_progress_presets_and_raw_ratio_are_saved(client, auth_user, expr):
    created = client.post("/api/notes/", json={"title": "Progress preset"})
    assert created.status_code == 200, created.text
    note = created.json()
    url = f"/api/note-docs/{note['id']}"
    saved = client.put(url, json={"completion_progress_expr": expr, "base_version": note["version"]})
    assert saved.status_code == 200, saved.text
    read = client.get(url).json()
    assert read["completion_progress_expr"] == expr
    assert read["completion_progress"] == (4 / 178 if expr == "4/178" else None)

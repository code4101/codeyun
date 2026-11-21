import uuid
from datetime import datetime

from backend.models import NoteEdge, NoteNode


def _numeric_note_id(note_id: str) -> int:
    return sum((index + 1) * ord(char) for index, char in enumerate(note_id)) % 1000000 + 1000


def make_note(
    auth_user,
    note_id: str,
    title: str,
    *,
    content: str = "",
    start_at: float,
    updated_at: float,
    progress: str | None = None,
    node_type: str = "note",
    private_level: int = 0,
    custom_fields=None,
):
    return NoteNode(
        id=note_id,
        numeric_id=_numeric_note_id(note_id),
        user_id=auth_user.id,
        title=title,
        content=content,
        weight=100,
        node_type=node_type,
        private_level=private_level,
        custom_fields=[*(custom_fields or []), *([] if progress is None else [["__completion_progress_expr", "string", progress]])],
        created_at=start_at,
        updated_at=updated_at,
        start_at=start_at,
        history=[],
    )


def make_edge(auth_user, source_id: str, target_id: str):
    return NoteEdge(
        id=str(uuid.uuid4()),
        user_id=auth_user.id,
        source_id=source_id,
        target_id=target_id,
        created_at=100.0,
    )


def month_start_timestamp(offset: int) -> float:
    now = datetime.now().astimezone()
    year = now.year
    month = now.month + offset

    while month <= 0:
        year -= 1
        month += 12
    while month > 12:
        year += 1
        month -= 12

    return datetime(year, month, 1, 12, 0, 0, tzinfo=now.tzinfo).timestamp()


def year_start_timestamp(offset: int) -> float:
    now = datetime.now().astimezone()
    return datetime(now.year + offset, 1, 1, 12, 0, 0, tzinfo=now.tzinfo).timestamp()


def test_query_program_scan_supports_ordered_reinclude(client, session, auth_user):
    session.add(make_note(auth_user, "note-open", "Open", start_at=100.0, updated_at=100.0))
    session.add(make_note(auth_user, "note-done", "Done", start_at=100.0, updated_at=200.0, progress="100%"))
    session.add(make_note(auth_user, "note-rescue", "Rescue", start_at=100.0, updated_at=300.0, progress="100%"))
    session.commit()

    response = client.post(
        "/api/notes/query-program",
        json={
            "executor": {"kind": "scan"},
            "program": {
                "select": {
                    "default": False,
                    "rules": [
                        {"action": "include", "matcher": {"kind": "all"}},
                        {
                            "action": "exclude",
                            "matcher": {"kind": "field", "field": "progress_state", "op": "eq", "value": "ratio"},
                        },
                        {"action": "include", "matcher": {"kind": "id", "ids": [_numeric_note_id("note-rescue")] }},
                    ],
                },
                "expand": {"default": False, "rules": []},
            },
            "result": {
                "include_edges": False,
                "order_by": "updated_at",
                "order_desc": False,
                "skip": 0,
                "limit": 10,
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["total_nodes"] == 2
    assert [node["id"] for node in payload["nodes"]] == [
        _numeric_note_id("note-open"),
        _numeric_note_id("note-rescue"),
    ]


def test_query_program_component_executor_supports_satellite_mode(client, session, auth_user):
    session.add(make_note(auth_user, "note-root", "Root", start_at=100.0, updated_at=100.0))
    session.add(make_note(auth_user, "note-parent", "Parent", start_at=100.0, updated_at=200.0))
    session.add(make_note(auth_user, "note-child", "Child", start_at=100.0, updated_at=300.0))
    session.add(make_note(auth_user, "note-leaf", "Leaf", start_at=100.0, updated_at=400.0))
    session.add(make_edge(auth_user, "note-parent", "note-root"))
    session.add(make_edge(auth_user, "note-root", "note-child"))
    session.add(make_edge(auth_user, "note-child", "note-leaf"))
    session.commit()

    response = client.post(
        "/api/notes/query-program",
        json={
            "executor": {
                "kind": "component",
                "seed_ids": [_numeric_note_id("note-root")],
                "mode": "satellite",
            },
            "program": {
                "expand": {
                    "default": False,
                    "rules": [{"action": "include", "matcher": {"kind": "all"}}],
                },
                "select": {"default": True, "rules": []},
            },
            "result": {
                "include_edges": True,
                "order_by": "updated_at",
                "order_desc": False,
                "skip": 0,
                "limit": 10,
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert [node["id"] for node in payload["nodes"]] == [
        _numeric_note_id("note-root"),
        _numeric_note_id("note-child"),
        _numeric_note_id("note-leaf"),
    ]
    assert {(edge["source_id"], edge["target_id"]) for edge in payload["edges"]} == {
        (_numeric_note_id("note-root"), _numeric_note_id("note-child")),
        (_numeric_note_id("note-child"), _numeric_note_id("note-leaf")),
    }


def test_query_program_keeps_expand_and_select_as_independent_channels(client, session, auth_user):
    session.add(make_note(auth_user, "note-root", "Root", start_at=100.0, updated_at=100.0))
    session.add(make_note(auth_user, "note-bridge", "Bridge", start_at=100.0, updated_at=200.0))
    session.add(make_note(auth_user, "note-leaf", "Leaf", start_at=100.0, updated_at=300.0))
    session.add(make_edge(auth_user, "note-root", "note-bridge"))
    session.add(make_edge(auth_user, "note-bridge", "note-leaf"))
    session.commit()

    response = client.post(
        "/api/notes/query-program",
        json={
            "executor": {
                "kind": "component",
                "seed_ids": [_numeric_note_id("note-root")],
                "mode": "planetary",
            },
            "program": {
                "expand": {
                    "default": False,
                    "rules": [{"action": "include", "matcher": {"kind": "all"}}],
                },
                "select": {
                    "default": False,
                    "rules": [
                        {"action": "include", "matcher": {"kind": "seed"}},
                        {"action": "include", "matcher": {"kind": "depth", "min_depth": 1, "max_depth": 1}},
                    ],
                },
            },
            "result": {
                "include_edges": True,
                "order_by": "updated_at",
                "order_desc": False,
                "skip": 0,
                "limit": 10,
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert [node["id"] for node in payload["nodes"]] == [
        _numeric_note_id("note-root"),
        _numeric_note_id("note-bridge"),
    ]
    assert {(edge["source_id"], edge["target_id"]) for edge in payload["edges"]} == {
        (_numeric_note_id("note-root"), _numeric_note_id("note-bridge")),
    }


def test_query_program_supports_native_relative_month_window_matcher(client, session, auth_user):
    inside = make_note(
        auth_user,
        "note-inside",
        "Inside",
        start_at=month_start_timestamp(0),
        updated_at=100.0,
    )
    outside = make_note(
        auth_user,
        "note-outside",
        "Outside",
        start_at=month_start_timestamp(-3),
        updated_at=200.0,
    )

    session.add(inside)
    session.add(outside)
    session.commit()

    response = client.post(
        "/api/notes/query-program",
        json={
            "executor": {"kind": "scan"},
            "program": {
                "expand": {"default": False, "rules": []},
                "select": {
                    "default": False,
                    "rules": [
                        {
                            "action": "include",
                            "matcher": {
                                "kind": "relative_month_window",
                                "field": "start_at",
                                "start_month_offset": -1,
                                "end_month_offset": 1,
                            },
                        }
                    ],
                },
            },
            "result": {
                "include_edges": False,
                "order_by": "updated_at",
                "order_desc": False,
                "skip": 0,
                "limit": 10,
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert [node["id"] for node in payload["nodes"]] == [_numeric_note_id("note-inside")]


def test_query_program_can_omit_custom_fields_in_list_response(client, session, auth_user):
    session.add(
        make_note(
            auth_user,
            "note-progress",
            "Progress",
            start_at=month_start_timestamp(0),
            updated_at=100.0,
            custom_fields=[["__completion_progress_expr", "string", "1/4"], ["owner", "string", "alice"]],
        )
    )
    session.commit()

    response = client.post(
        "/api/notes/query-program",
        json={
            "executor": {"kind": "scan"},
            "program": {
                "expand": {"default": False, "rules": []},
                "select": {
                    "default": False,
                    "rules": [
                        {
                            "action": "include",
                            "matcher": {
                                "kind": "relative_month_window",
                                "field": "start_at",
                                "start_month_offset": -1,
                                "end_month_offset": 1,
                            },
                        }
                    ],
                },
            },
            "result": {
                "include_edges": False,
                "include_custom_fields": False,
                "order_by": "updated_at",
                "order_desc": False,
                "skip": 0,
                "limit": 10,
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["total_nodes"] == 1
    assert payload["nodes"][0]["custom_fields"] == []
    assert payload["nodes"][0]["completion_progress_expr"] == "1/4"
    assert payload["nodes"][0]["completion_progress"] == 0.25


def test_query_program_supports_field_between_with_relative_time_values(client, session, auth_user):
    inside = make_note(
        auth_user,
        "note-relative-inside",
        "Inside",
        start_at=month_start_timestamp(0),
        updated_at=100.0,
    )
    outside = make_note(
        auth_user,
        "note-relative-outside",
        "Outside",
        start_at=month_start_timestamp(-4),
        updated_at=200.0,
    )

    session.add(inside)
    session.add(outside)
    session.commit()

    response = client.post(
        "/api/notes/query-program",
        json={
            "executor": {"kind": "scan"},
            "program": {
                "expand": {"default": False, "rules": []},
                "select": {
                    "default": False,
                    "rules": [
                        {
                            "action": "include",
                            "matcher": {
                                "kind": "field",
                                "field": "start_at",
                                "op": "between",
                                "time_values": [
                                    {"kind": "relative", "unit": "month", "offset": -1, "boundary": "start"},
                                    {"kind": "relative", "unit": "month", "offset": 1, "boundary": "end"},
                                ],
                            },
                        }
                    ],
                },
            },
            "result": {
                "include_edges": False,
                "order_by": "updated_at",
                "order_desc": False,
                "skip": 0,
                "limit": 10,
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert [node["id"] for node in payload["nodes"]] == [_numeric_note_id("note-relative-inside")]


def test_query_program_supports_relative_year_time_values(client, session, auth_user):
    session.add(make_note(
        auth_user,
        "note-this-year",
        "This Year",
        start_at=year_start_timestamp(0),
        updated_at=100.0,
    ))
    session.add(make_note(
        auth_user,
        "note-last-year",
        "Last Year",
        start_at=year_start_timestamp(-1),
        updated_at=200.0,
    ))
    session.commit()

    response = client.post(
        "/api/notes/query-program",
        json={
            "executor": {"kind": "scan"},
            "program": {
                "expand": {"default": False, "rules": []},
                "select": {
                    "default": False,
                    "rules": [
                        {
                            "action": "include",
                            "matcher": {
                                "kind": "field",
                                "field": "start_at",
                                "op": "between",
                                "time_values": [
                                    {"kind": "relative", "unit": "year", "offset": 0, "boundary": "start"},
                                    {"kind": "relative", "unit": "year", "offset": 0, "boundary": "end"},
                                ],
                            },
                        }
                    ],
                },
            },
            "result": {
                "include_edges": False,
                "order_by": "updated_at",
                "order_desc": False,
                "skip": 0,
                "limit": 10,
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert [node["id"] for node in payload["nodes"]] == [_numeric_note_id("note-this-year")]


def test_query_program_supports_private_level_field_matcher(client, session, auth_user):
    session.add(make_note(auth_user, "note-public", "Public", start_at=100.0, updated_at=100.0, private_level=0))
    session.add(make_note(auth_user, "note-private", "Private", start_at=100.0, updated_at=200.0, private_level=1))
    session.commit()

    response = client.post(
        "/api/notes/query-program",
        json={
            "executor": {"kind": "scan"},
            "program": {
                "expand": {"default": False, "rules": []},
                "select": {
                    "default": False,
                    "rules": [
                        {
                            "action": "include",
                            "matcher": {
                                "kind": "field",
                                "field": "private_level",
                                "op": "gte",
                                "value": 1,
                            },
                        }
                    ],
                },
            },
            "result": {
                "include_edges": False,
                "order_by": "updated_at",
                "order_desc": False,
                "skip": 0,
                "limit": 10,
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert [node["id"] for node in payload["nodes"]] == [_numeric_note_id("note-private")]


def test_query_program_supports_title_regex_and_not_contains_matchers(client, session, auth_user):
    session.add(make_note(auth_user, "note-dash", "-", start_at=100.0, updated_at=100.0))
    session.add(make_note(auth_user, "note-double", "--", start_at=100.0, updated_at=200.0))
    session.add(make_note(auth_user, "note-clean", "Task", start_at=100.0, updated_at=300.0))
    session.commit()

    regex_response = client.post(
        "/api/notes/query-program",
        json={
            "executor": {"kind": "scan"},
            "program": {
                "expand": {"default": False, "rules": []},
                "select": {
                    "default": False,
                    "rules": [
                        {
                            "action": "include",
                            "matcher": {
                                "kind": "field",
                                "field": "title",
                                "op": "regex_search",
                                "value": "^-$",
                            },
                        }
                    ],
                },
            },
            "result": {
                "include_edges": False,
                "order_by": "updated_at",
                "order_desc": False,
                "skip": 0,
                "limit": 10,
            },
        },
    )

    assert regex_response.status_code == 200
    regex_payload = regex_response.json()
    assert [node["id"] for node in regex_payload["nodes"]] == [_numeric_note_id("note-dash")]

    not_contains_response = client.post(
        "/api/notes/query-program",
        json={
            "executor": {"kind": "scan"},
            "program": {
                "expand": {"default": False, "rules": []},
                "select": {
                    "default": False,
                    "rules": [
                        {
                            "action": "include",
                            "matcher": {
                                "kind": "field",
                                "field": "title",
                                "op": "not_contains",
                                "value": "-",
                            },
                        }
                    ],
                },
            },
            "result": {
                "include_edges": False,
                "order_by": "updated_at",
                "order_desc": False,
                "skip": 0,
                "limit": 10,
            },
        },
    )

    assert not_contains_response.status_code == 200
    not_contains_payload = not_contains_response.json()
    assert [node["id"] for node in not_contains_payload["nodes"]] == [_numeric_note_id("note-clean")]


def test_query_program_supports_full_text_matcher_ordered_by_updated_time(client, session, auth_user):
    session.add(make_note(
        auth_user,
        "note-old-body",
        "Old",
        content="<p>contains search target in the body</p>",
        start_at=100.0,
        updated_at=100.0,
    ))
    session.add(make_note(
        auth_user,
        "note-title",
        "Search Target",
        content="",
        start_at=100.0,
        updated_at=200.0,
    ))
    session.add(make_note(
        auth_user,
        "note-new-body",
        "Newest",
        content="<p>newer body has search target</p>",
        start_at=100.0,
        updated_at=300.0,
    ))
    session.add(make_note(
        auth_user,
        "note-custom-field",
        "Custom Field",
        content="<p>nothing in body</p>",
        custom_fields=[
            ["CDK", "string", "S63RJH5ZWLB0ZGBY"],
            ["渠道", "string", "search target member shop"],
        ],
        start_at=100.0,
        updated_at=250.0,
    ))
    session.add(make_note(
        auth_user,
        "note-system-field",
        "System Field",
        content="<p>nothing in body</p>",
        custom_fields=[["__hidden", "string", "search target"]],
        start_at=100.0,
        updated_at=225.0,
    ))
    session.add(make_note(
        auth_user,
        "note-miss",
        "Other",
        content="<p>nothing relevant</p>",
        start_at=100.0,
        updated_at=400.0,
    ))
    session.commit()

    response = client.post(
        "/api/notes/query-program",
        json={
            "executor": {"kind": "scan"},
            "program": {
                "expand": {"default": False, "rules": []},
                "select": {
                    "default": False,
                    "rules": [
                        {
                            "action": "include",
                            "matcher": {
                                "kind": "full_text_contains",
                                "value": "search target",
                            },
                        }
                    ],
                },
            },
            "result": {
                "include_edges": False,
                "order_by": "updated_at",
                "order_desc": True,
                "skip": 0,
                "limit": 10,
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["total_nodes"] == 4
    assert [node["id"] for node in payload["nodes"]] == [
        _numeric_note_id("note-new-body"),
        _numeric_note_id("note-custom-field"),
        _numeric_note_id("note-title"),
        _numeric_note_id("note-old-body"),
    ]


def test_query_program_supports_filter_action_as_result_narrowing(client, session, auth_user):
    session.add(make_note(
        auth_user,
        "note-date-only",
        "Date Only",
        content="<p>does not contain the keyword</p>",
        start_at=100.0,
        updated_at=300.0,
    ))
    session.add(make_note(
        auth_user,
        "note-keyword",
        "Keyword",
        content="<p>contains codex in the body</p>",
        start_at=100.0,
        updated_at=200.0,
    ))
    session.add(make_note(
        auth_user,
        "note-before-range",
        "Before Range",
        content="<p>contains codex but starts too early</p>",
        start_at=50.0,
        updated_at=100.0,
    ))
    session.commit()

    response = client.post(
        "/api/notes/query-program",
        json={
            "executor": {"kind": "scan"},
            "program": {
                "expand": {"default": False, "rules": []},
                "select": {
                    "default": False,
                    "rules": [
                        {
                            "action": "include",
                            "matcher": {
                                "kind": "field",
                                "field": "start_at",
                                "op": "gte",
                                "value": 100.0,
                            },
                        },
                        {
                            "action": "filter",
                            "matcher": {
                                "kind": "full_text_contains",
                                "value": "codex",
                            },
                        },
                    ],
                },
            },
            "result": {
                "include_edges": False,
                "order_by": "updated_at",
                "order_desc": True,
                "skip": 0,
                "limit": 10,
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["total_nodes"] == 1
    assert [node["id"] for node in payload["nodes"]] == [_numeric_note_id("note-keyword")]

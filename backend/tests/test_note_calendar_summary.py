from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from backend.api.routes.notes.notes import _try_execute_note_calendar_summary_sql_scan
from backend.models import NoteNode, User
from backend.schemas import (
    NoteCalendarSummaryBucketRequest,
    NoteCalendarSummaryRequest,
    NoteProgramExecutor,
    NoteProgramMatcher,
    NoteProgramRequest,
    NoteProgramRule,
)


def _session_with_notes():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    session = Session(engine)
    user = User(id=1, username="alice", hashed_password="x")
    session.add(user)
    session.add_all(
        [
            NoteNode(id="n1", numeric_id=101, user_id=1, title="public a", start_at=10, private_level=0),
            NoteNode(id="n2", numeric_id=102, user_id=1, title="private", start_at=20, private_level=1),
            NoteNode(id="n3", numeric_id=103, user_id=1, title="public b", start_at=30, private_level=0),
        ]
    )
    session.commit()
    return session, user


def _summary_request(*tail_rules: NoteProgramRule) -> NoteCalendarSummaryRequest:
    request = NoteProgramRequest(executor=NoteProgramExecutor(kind="scan"))
    request.program.select.default = False
    request.program.select.rules = [
        NoteProgramRule(
            action="include",
            matcher=NoteProgramMatcher(kind="field", field="start_at", op="between", values=[0, 100]),
        ),
        *tail_rules,
    ]
    request.result.include_edges = False
    request.result.order_by = "start_at"
    request.result.order_desc = False
    request.result.limit = 100
    return NoteCalendarSummaryRequest(
        min_weight=0,
        query=request,
        buckets=[NoteCalendarSummaryBucketRequest(key="all", start_at=0, end_at=100, mode="era", limit=10)],
    )


def test_calendar_summary_applies_private_level_filter():
    session, user = _session_with_notes()
    try:
        summary = _summary_request(
            NoteProgramRule(
                action="filter",
                matcher=NoteProgramMatcher(kind="field", field="private_level", op="lte", value=0),
            )
        )

        result = _try_execute_note_calendar_summary_sql_scan(
            summary,
            current_user=user,
            user_id=user.id,
            session=session,
        )

        assert result is not None
        assert result["total_nodes"] == 2
        assert result["buckets"][0]["total_nodes"] == 2
        assert {node["title"] for node in result["nodes"]} == {"public a", "public b"}
    finally:
        session.close()


def test_calendar_summary_rejects_non_filter_tail_rule():
    session, user = _session_with_notes()
    try:
        summary = _summary_request(
            NoteProgramRule(
                action="exclude",
                matcher=NoteProgramMatcher(kind="field", field="private_level", op="gte", value=1),
            )
        )

        result = _try_execute_note_calendar_summary_sql_scan(
            summary,
            current_user=user,
            user_id=user.id,
            session=session,
        )

        assert result is None
    finally:
        session.close()


def test_calendar_summary_applies_custom_field_exclude_rule():
    session, user = _session_with_notes()
    try:
        note = session.get(NoteNode, "n1")
        assert note is not None
        note.custom_fields = [["wechat_daily_source", "来源", "mf:v4_db_storage"]]
        session.add(note)
        session.commit()

        summary = _summary_request(
            NoteProgramRule(
                action="exclude",
                matcher=NoteProgramMatcher(
                    kind="field",
                    field="custom_fields.wechat_daily_source",
                    op="eq",
                    value="mf:v4_db_storage",
                ),
            )
        )

        result = _try_execute_note_calendar_summary_sql_scan(
            summary,
            current_user=user,
            user_id=user.id,
            session=session,
        )

        assert result is not None
        assert result["total_nodes"] == 2
        assert result["buckets"][0]["total_nodes"] == 2
        assert {node["title"] for node in result["nodes"]} == {"private", "public b"}
    finally:
        session.close()


def test_calendar_summary_can_skip_flat_nodes_payload():
    session, user = _session_with_notes()
    try:
        summary = _summary_request()
        summary.include_flat_nodes = False

        result = _try_execute_note_calendar_summary_sql_scan(
            summary,
            current_user=user,
            user_id=user.id,
            session=session,
        )

        assert result is not None
        assert result["total_nodes"] == 3
        assert result["nodes"] == []
        assert result["buckets"][0]["total_nodes"] == 3
        assert {node["title"] for node in result["buckets"][0]["nodes"]} == {"public a", "private", "public b"}
    finally:
        session.close()


def test_compact_calendar_summary_keeps_progress_and_priority_without_bulk_attributes():
    session, user = _session_with_notes()
    try:
        note = session.get(NoteNode, "n3")
        note.weight = 2
        note.lifecycle_stage = "done"
        note.custom_fields = [["source_kind", "string", "week_group"], ["__completion_progress_expr", "string", "41/83"], ["bulk", "string", "x"*30000]]
        session.add(note); session.commit()
        request = _summary_request()
        request.compact = True
        request.buckets[0].mode = "year"
        request.buckets[0].limit = 1
        result = _try_execute_note_calendar_summary_sql_scan(request,current_user=user,user_id=user.id,session=session)
        bucket = result["buckets"][0]
        assert bucket["total_nodes"] == 3
        assert len(bucket["nodes"]) == 1
        selected = bucket["nodes"][0]
        assert selected["weight"] == 2
        assert selected["completion_progress_expr"] == "41/83"
        assert abs(selected["completion_progress"]-41/83)<.0001
        assert {f[0] for f in selected["custom_fields"]} == {"source_kind", "__completion_progress_expr"}
        session.refresh(note)
        assert len(note.custom_fields[2][2]) == 30000
    finally: session.close()


def test_calendar_summary_samples_same_weight_across_entire_period():
    session, user = _session_with_notes()
    try:
        session.add_all([NoteNode(id=f"sample-{i}", numeric_id=200+i, user_id=1,
            title=f"month-{i}", start_at=i*8, weight=1) for i in range(12)])
        session.commit()
        request = _summary_request()
        request.buckets[0].mode = "year"
        request.buckets[0].limit = 6
        result = _try_execute_note_calendar_summary_sql_scan(request,current_user=user,user_id=user.id,session=session)
        assert [n["title"] for n in result["buckets"][0]["nodes"]] == [f"month-{i}" for i in (0,2,4,7,9,11)]
        request.buckets[0].limit = 1
        result = _try_execute_note_calendar_summary_sql_scan(request,current_user=user,user_id=user.id,session=session)
        assert result["buckets"][0]["nodes"][0]["weight"] == 1
    finally:
        session.close()


def test_temporal_sampler_does_not_overrepresent_dense_early_days():
    from backend.api.routes.notes.notes import _select_calendar_summary_candidates
    times = [i/100 for i in range(100)] + [30,60,90]
    candidates = [(0,t,{"id":str(i),"weight":0}) for i,t in enumerate(times)]
    assert [v[1] for v in _select_calendar_summary_candidates(candidates,4)] == [0,30,60,90]
    assert _select_calendar_summary_candidates(candidates,0) == []
    tied = [(0,0,{"id":str(i),"weight":0}) for i in range(12)]
    assert len({v[2]["id"] for v in _select_calendar_summary_candidates(tied,6)}) == 6


def test_summary_default_weight_scope_and_load_more_exclusions():
    session, user = _session_with_notes()
    try:
        for i in range(12):
            session.add(NoteNode(id=f"weighted-{i}", numeric_id=300+i, user_id=1,
                title=f"weighted-{i}", start_at=i*8, weight=2 if i < 3 else 1))
        session.add(NoteNode(id="negative",numeric_id=500,user_id=1,title="negative",start_at=5,weight=-1))
        session.commit()
        request = _summary_request()
        request.min_weight = NoteCalendarSummaryRequest(query=request.query).min_weight
        request.buckets[0].mode = "year"
        request.buckets[0].limit = 5
        seen = set()
        for expected_weights in ([1, 1, 2, 2, 2], [1]*5, [0, 0, 0, 1, 1], []):
            request.buckets[0].exclude_ids = list(seen)
            result = _try_execute_note_calendar_summary_sql_scan(request,current_user=user,user_id=user.id,session=session)
            bucket = result["buckets"][0]
            assert bucket["total_nodes"] == result["total_nodes"] == 15
            assert sorted(n["weight"] for n in bucket["nodes"]) == expected_weights
            ids = {str(n["id"]) for n in bucket["nodes"]}
            assert not ids & seen
            seen |= ids
        assert len(seen) == 15
    finally:
        session.close()


def test_calendar_summary_fills_initial_limit_from_zero_weight_group():
    from backend.api.routes.notes.notes import _select_calendar_summary_candidates

    high = [(2, 92, {"id": "high"})]
    medium = [(1, 16 + i, {"id": f"medium-{i}"}) for i in range(4)]
    zero = [(0, i, {"id": f"zero-{i}"}) for i in range(19)]
    picked = _select_calendar_summary_candidates(high + medium + zero, 15)
    assert [weight for weight, _, _ in picked].count(2) == 1
    assert [weight for weight, _, _ in picked].count(1) == 4
    assert [ts for weight, ts, _ in picked if weight == 0] == list(range(0, 19, 2))

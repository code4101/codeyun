from sqlalchemy.pool import StaticPool
from sqlalchemy.exc import OperationalError
from sqlmodel import SQLModel, Session, create_engine, select

from backend.core.fanxiu.mail import runtime_sync
from backend.core.fanxiu.mail import runtime_store
from backend.core.fanxiu.mail import store as mail_store
from backend.models import FanxiuMailRecord


def _session() -> Session:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    return Session(engine)


def _snapshot(*items: dict) -> dict:
    return {
        "ok": True,
        "complete": True,
        "decoded_count": len(items),
        "total": len(items),
        "captured_at": "2026-08-04 15:00:00",
        "items": list(items),
        "evidence": {"pid": 123},
    }


def test_runtime_reward_merge_replaces_unknown_names_without_losing_history():
    from backend.core.fanxiu.mail.policy import fanxiu_mail_rewards_unresolved

    old_rewards = [{"item_id": "123", "item_name": "未知道具 #123", "amount": 1}]
    params = {"items": [{"value": "历史参数"}]}
    previous = {
        "mail_rewards": old_rewards,
        "mail_rewards_summary": "未知道具 #123",
        "mail_rewards_unresolved": True,
        "mail_rewards_unresolved_reason": "previous decode missing",
        "has_attachment_hint": True,
        "orphan_action_status": "unresolved",
        "packet_orphan_action": {"id": "historical-event"},
        "mail_content_text": "历史完整正文",
        "mailVo": {"i18nParams": params},
        "seat_eviction_event": {"domain": "lundao"},
    }
    rewards = [{"item_id": "123", "item_name": "已解析材料", "amount": 2,
                "name_source": "runtime_localization"}]
    current = {"mail_rewards": rewards, "mailVo": {}, "mail_content_text": "",
               "runtime": {"has_attachment": True}}
    merged = runtime_sync._merge_runtime_mail_payload(previous, current)
    assert merged["mail_rewards"] == rewards
    assert "已解析材料" in merged["mail_rewards_summary"]
    assert not fanxiu_mail_rewards_unresolved(merged)
    assert merged["historical_reward_evidence"]["mail_rewards"] == old_rewards
    assert merged["historical_reward_evidence"]["packet_orphan_action"] == {"id": "historical-event"}
    assert merged["mail_content_text"] == "历史完整正文"
    assert merged["mailVo"]["i18nParams"] == params
    assert merged["seat_eviction_event"] == {"domain": "lundao"}
    assert runtime_sync._merge_runtime_mail_payload(merged, current) == merged
    assert previous["mail_rewards_unresolved"] is True


def test_runtime_attachment_without_decoded_rewards_still_fails_closed():
    from backend.core.fanxiu.mail.policy import fanxiu_mail_rewards_unresolved

    merged = runtime_sync._merge_runtime_mail_payload(
        {"mail_rewards": [{"item_id": "123", "item_name": "过去奖励", "amount": 1}]},
        {"mail_rewards": [], "runtime": {"has_attachment": True}},
    )
    assert merged["mail_rewards"] == []
    assert fanxiu_mail_rewards_unresolved(merged)


def test_live_envelope_title_overrides_stale_export_without_overriding_mail_vo(monkeypatch):
    monkeypatch.setattr(runtime_sync, "ensure_fanxiu_mail_table", lambda: None)
    monkeypatch.setattr(mail_store, "ensure_fanxiu_mail_table", lambda: None)
    monkeypatch.setattr(runtime_sync, "load_fanxiu_mail_envelope_titles", lambda: {
        49001: {"title_plain": "西游降魔榜单奖励"},
    })
    common = dict(type=49001, create_time=1793980795042, locked=False, rewards=[])
    with _session() as session:
        runtime_sync.sync_fanxiu_mail_runtime_snapshot(session, _snapshot(
            dict(common, id="101", title="", runtime_envelope_title="玄天镇魔榜单奖励"),
            dict(common, id="102", title="服务器专用标题", runtime_envelope_title="玄天镇魔榜单奖励"),
            dict(common, id="103", title=""),
        ))
        rows = {row.mail_id: row for row in session.exec(select(FanxiuMailRecord)).all()}
        assert rows["101"].title == "玄天镇魔榜单奖励"
        assert rows["101"].payload["runtime"]["title"] == ""
        assert rows["102"].title == "服务器专用标题"
        assert rows["103"].title == "西游降魔榜单奖励"


def test_runtime_snapshot_persists_exact_claim_and_attachment_facts(monkeypatch):
    monkeypatch.setattr(runtime_sync, "ensure_fanxiu_mail_table", lambda: None)
    monkeypatch.setattr(mail_store, "ensure_fanxiu_mail_table", lambda: None)
    monkeypatch.setattr(runtime_sync, "load_fanxiu_mail_envelope_titles", lambda: {61: {"title_plain": "环身·幻灵天火"}})
    session = _session()

    result = runtime_sync.sync_fanxiu_mail_runtime_snapshot(
        session,
        _snapshot(
            {
                "id": "101",
                "type": 61,
                "create_time": 1785838800000,
                "reward_getted": False,
                "locked": True,
                "has_attachment": True,
                "attachment_count": 1,
                "rewards": [{"type": 0, "code": 10001001, "amount": 100}],
            },
            {
                "id": "102",
                "type": 61,
                "create_time": 1785838700000,
                "reward_getted": True,
                "locked": False,
                "has_attachment": True,
                "attachment_count": 1,
                "rewards": [{"type": 0, "code": 10001001, "amount": 100}],
            },
        ),
    )

    rows = {row.mail_id: row for row in session.exec(select(FanxiuMailRecord)).all()}
    timings = result.pop("projection_timings")
    attempts = result.pop("projection_attempts")
    assert set(timings) == {"catalogue", "load_existing", "present_rows",
                            "load_absent_autoflush", "absent_rows", "commit_flush"}
    assert all(value >= 0 for value in timings.values())
    assert len(attempts) == 1 and attempts[0]["write_lock_retry"] is False
    assert result == {
        "ok": True,
        "complete": True,
        "source": "runtime_memory",
        "record_count": 2,
        "inserted": 2,
        "updated": 0,
        "absent": 0,
        "captured_at": "2026-08-04 15:00:00",
        "sequence_fingerprint": result["sequence_fingerprint"],
    }
    assert result["sequence_fingerprint"]
    assert rows["101"].runtime_index == 0
    assert rows["102"].runtime_index == 1
    assert rows["101"].runtime_sequence_fingerprint == result["sequence_fingerprint"]

    sequence = runtime_store.current_runtime_mail_sequence(lambda: session.get_bind())
    assert [row.mail_id for row in sequence] == ["101", "102"]
    sequence_snapshot = runtime_store.current_runtime_mail_sequence_snapshot(
        lambda: session.get_bind()
    )
    assert sequence_snapshot["complete"] is True
    assert sequence_snapshot["sequence_fingerprint"] == result["sequence_fingerprint"]
    assert [item["mail_id"] for item in sequence_snapshot["items"]] == ["101", "102"]
    assert rows["101"].status == "锁定"
    assert rows["101"].execution_status == "unclaimed"
    assert rows["101"].present_in_runtime is True
    assert rows["101"].attachment_count == 1
    assert rows["102"].status == "已领"
    assert rows["102"].execution_status == "claimed"
    assert rows["102"].reward_getted is True
    assert rows["102"].action_policy == ""


def test_runtime_snapshot_preserves_rich_historical_payload_without_raw_source_metadata(monkeypatch):
    monkeypatch.setattr(runtime_sync, "ensure_fanxiu_mail_table", lambda: None)
    monkeypatch.setattr(mail_store, "ensure_fanxiu_mail_table", lambda: None)
    monkeypatch.setattr(runtime_sync, "load_fanxiu_mail_envelope_titles", lambda: {2107: {"title_plain": "论道被请离"}})
    session = _session()
    rich_params = {"items": [{"_class": "I18nParam2Name", "value": "对手", "_super": {"key": "NAME"}}]}
    session.add(
        FanxiuMailRecord(
            mail_key="id:rich",
            mail_id="rich",
            mail_type="2107",
            title="论道被请离",
            source="packet",
            payload={
                "mailVo": {"id": "rich", "type": 2107, "i18nParams": rich_params},
                "mail_content_text": "完整正文",
                "packet": {
                    "pcap_name": "real.pcap",
                    "mail_rewards": [{"item_id": "1001", "amount": 2}],
                },
                "seat_eviction_event": {"domain": "lundao", "event": "seat_eviction"},
            },
        )
    )
    session.commit()

    runtime_sync.sync_fanxiu_mail_runtime_snapshot(
        session,
        _snapshot({
            "id": "rich", "type": 2107, "title": "论道被请离",
            "create_time": 1785838800000, "reward_getted": False,
            "locked": False, "has_attachment": False, "rewards": [],
        }),
    )

    row = session.exec(select(FanxiuMailRecord).where(FanxiuMailRecord.mail_id == "rich")).one()
    assert row.source == "runtime_memory"
    assert row.payload["source_layers"] == ["historical_import", "runtime_memory"]
    assert row.payload["mailVo"]["i18nParams"] == rich_params
    assert row.payload["mail_content_text"] == "完整正文"
    assert "packet" not in row.payload
    assert row.payload["mail_rewards"] == []
    assert row.payload["historical_reward_evidence"]["mail_rewards"] == [{"item_id": "1001", "amount": 2}]
    assert row.payload["seat_eviction_event"]["domain"] == "lundao"
    assert row.payload["runtime"]["id"] == "rich"


def test_complete_snapshot_keeps_disappeared_mail_as_inferred_claimed_history(monkeypatch):
    monkeypatch.setattr(runtime_sync, "ensure_fanxiu_mail_table", lambda: None)
    monkeypatch.setattr(mail_store, "ensure_fanxiu_mail_table", lambda: None)
    monkeypatch.setattr(runtime_sync, "load_fanxiu_mail_envelope_titles", lambda: {})
    session = _session()
    item = {
        "id": "gone",
        "type": 1,
        "create_time": 1785838800000,
        "reward_getted": False,
        "locked": False,
        "has_attachment": True,
        "attachment_count": 1,
        "rewards": [{"code": 1, "amount": 1}],
    }
    runtime_sync.sync_fanxiu_mail_runtime_snapshot(session, _snapshot(item))

    result = runtime_sync.sync_fanxiu_mail_runtime_snapshot(session, _snapshot())
    row = session.exec(select(FanxiuMailRecord).where(FanxiuMailRecord.mail_id == "gone")).one()

    assert result["absent"] == 1
    assert row.execution_status == "claimed_absent"
    assert row.status == "已领"
    assert row.present_in_runtime is False
    assert row.reward_getted is False
    assert row.evidence["runtime_absence_claim"]["inferred"] is True


def test_incomplete_snapshot_never_changes_database(monkeypatch):
    monkeypatch.setattr(runtime_sync, "ensure_fanxiu_mail_table", lambda: None)
    monkeypatch.setattr(runtime_sync, "load_fanxiu_mail_envelope_titles", lambda: {})
    session = _session()
    result = runtime_sync.sync_fanxiu_mail_runtime_snapshot(
        session,
        {"ok": False, "complete": False, "reason": "model_not_loaded"},
    )
    assert result["ok"] is False
    assert session.exec(select(FanxiuMailRecord)).all() == []


def test_runtime_sync_reports_read_projection_and_cache_timings(monkeypatch):
    snapshot = {
        "ok": True,
        "complete": True,
        "elapsed_seconds": 8.25,
        "timings": {"snapshot_decode": 7.75},
        "evidence": {"root_cache_hit": True},
    }
    monkeypatch.setattr(
        "backend.core.fanxiu.instrumentation.mail.read_mail_snapshot",
        lambda: snapshot,
    )
    monkeypatch.setattr(
        runtime_sync,
        "sync_fanxiu_mail_runtime_snapshot",
        lambda _session, received: {"ok": received is snapshot},
    )

    result = runtime_sync.sync_fanxiu_mail_from_runtime(object())  # type: ignore[arg-type]

    assert result["ok"] is True
    assert result["runtime_elapsed_seconds"] == 8.25
    assert result["runtime_timings"] == {"snapshot_decode": 7.75}
    assert result["projection_elapsed_seconds"] >= 0
    assert result["elapsed_seconds"] >= result["projection_elapsed_seconds"]
    assert result["root_cache_hit"] is True


def test_runtime_snapshot_retries_same_verified_snapshot_after_sqlite_writer_race(monkeypatch):
    class _Session:
        rollback_count = 0

        def rollback(self):
            self.rollback_count += 1

    session = _Session()
    seen_snapshots = []

    def _once(received_session, received_snapshot, **diagnostic_options):
        seen_snapshots.append((received_session, received_snapshot))
        if len(seen_snapshots) == 1:
            raise OperationalError("INSERT", {}, Exception("database is locked"))
        return {"ok": True}

    monkeypatch.setattr(runtime_sync, "_sync_fanxiu_mail_runtime_snapshot_once", _once)
    monkeypatch.setattr(runtime_sync.time, "sleep", lambda _seconds: None)
    snapshot = _snapshot({"id": "retryable"})

    result = runtime_sync.sync_fanxiu_mail_runtime_snapshot(session, snapshot)
    assert result["ok"] is True
    assert [x["write_lock_retry"] for x in result["projection_attempts"]] == [True, False]
    assert result["projection_attempts"][0]["retry_delay_seconds"] == 0.2
    assert all(x["elapsed_seconds"] >= 0 for x in result["projection_attempts"])
    assert session.rollback_count == 1
    assert [received for _, received in seen_snapshots] == [snapshot, snapshot]


def test_directly_claimed_mail_keeps_direct_evidence_after_leaving_list(monkeypatch):
    monkeypatch.setattr(runtime_sync, "ensure_fanxiu_mail_table", lambda: None)
    monkeypatch.setattr(mail_store, "ensure_fanxiu_mail_table", lambda: None)
    monkeypatch.setattr(runtime_sync, "load_fanxiu_mail_envelope_titles", lambda: {})
    session = _session()
    item = {
        "id": "claimed",
        "type": 1,
        "create_time": 1785838800000,
        "reward_getted": True,
        "locked": False,
        "has_attachment": True,
        "attachment_count": 1,
        "rewards": [{"code": 1, "amount": 1}],
    }
    runtime_sync.sync_fanxiu_mail_runtime_snapshot(session, _snapshot(item))

    runtime_sync.sync_fanxiu_mail_runtime_snapshot(session, _snapshot())
    row = session.exec(select(FanxiuMailRecord).where(FanxiuMailRecord.mail_id == "claimed")).one()

    assert row.execution_status == "claimed"
    assert row.status == "已领"
    assert row.present_in_runtime is False
    assert row.reward_getted is True
    assert row.evidence["runtime_absence_claim"]["inferred"] is False


def test_new_runtime_mail_rewards_are_enriched_from_item_catalog(monkeypatch):
    monkeypatch.setattr(runtime_sync, "ensure_fanxiu_mail_table", lambda: None)
    monkeypatch.setattr(mail_store, "ensure_fanxiu_mail_table", lambda: None)
    monkeypatch.setattr(runtime_sync, "load_fanxiu_mail_envelope_titles", lambda: {})
    monkeypatch.setattr(
        runtime_sync,
        "_load_mail_item_name_index",
        lambda: {
            "1001": {
                "name": "灵石",
                "type": "货币",
                "source": "item_catalog",
            }
        },
    )
    session = _session()

    runtime_sync.sync_fanxiu_mail_runtime_snapshot(
        session,
        _snapshot(
            {
                "id": "new-mail",
                "title": "香车馈赠",
                "create_time": 1785838800000,
                "reward_getted": False,
                "locked": False,
                "has_attachment": True,
                "attachment_count": 1,
                "rewards": [{"type": 0, "code": 1001, "amount": 153}],
            }
        ),
    )

    row = session.exec(
        select(FanxiuMailRecord).where(FanxiuMailRecord.mail_id == "new-mail")
    ).one()
    rewards = row.payload["mail_rewards"]
    assert rewards[0]["item_name"] == "灵石"
    assert rewards[0]["name_source"] == "item_catalog"
    assert row.desired_status == "可领"
    assert row.action_policy == "claim"


def test_title_whitelist_never_overrides_faze_lock_in_runtime_snapshot(monkeypatch):
    monkeypatch.setattr(runtime_sync, "ensure_fanxiu_mail_table", lambda: None)
    monkeypatch.setattr(mail_store, "ensure_fanxiu_mail_table", lambda: None)
    monkeypatch.setattr(runtime_sync, "load_fanxiu_mail_envelope_titles", lambda: {})
    monkeypatch.setattr(
        runtime_sync,
        "_load_mail_item_name_index",
        lambda: {
            "10080012": {
                "name": "魔道法则",
                "type": "法则",
                "source": "item_catalog",
            }
        },
    )
    session = _session()

    runtime_sync.sync_fanxiu_mail_runtime_snapshot(
        session,
        _snapshot(
            {
                "id": "faze-whitelist-mail",
                "title": "魔狱封阵奖励",
                "create_time": 1785838800000,
                "reward_getted": False,
                "locked": False,
                "has_attachment": True,
                "attachment_count": 1,
                "rewards": [{"type": 0, "code": 10080012, "amount": 1}],
            }
        ),
    )

    row = session.exec(
        select(FanxiuMailRecord).where(FanxiuMailRecord.mail_id == "faze-whitelist-mail")
    ).one()
    assert row.desired_status == "锁定"
    assert row.action_policy == ""


def test_runtime_snapshot_overrides_stale_ui_lock_evidence(monkeypatch):
    monkeypatch.setattr(runtime_sync, "ensure_fanxiu_mail_table", lambda: None)
    monkeypatch.setattr(mail_store, "ensure_fanxiu_mail_table", lambda: None)
    monkeypatch.setattr(runtime_sync, "load_fanxiu_mail_envelope_titles", lambda: {})
    session = _session()
    item = {
        "id": "ui-locked-mail",
        "title": "未取之宝",
        "create_time": 1785838800000,
        "reward_getted": False,
        "locked": False,
        "has_attachment": True,
        "attachment_count": 1,
        "rewards": [{"type": 0, "code": 1001, "amount": 1}],
    }
    runtime_sync.sync_fanxiu_mail_runtime_snapshot(session, _snapshot(item))
    row = session.exec(
        select(FanxiuMailRecord).where(FanxiuMailRecord.mail_id == "ui-locked-mail")
    ).one()
    row.locked = True
    row.evidence = {
        **(row.evidence or {}),
        "mail_lock": {"source": "ui_lock_icon", "score": 100},
    }
    session.add(row)
    session.commit()

    runtime_sync.sync_fanxiu_mail_runtime_snapshot(session, _snapshot(item))
    session.refresh(row)

    assert row.locked is False
    assert row.status == "留存"
    assert row.desired_status == "可领"
    assert row.action_policy == "claim"
    assert row.evidence["mail_lock"]["source"] == "ui_lock_icon"


def test_content_template_consumes_i18n_params_in_order():
    from backend.core.fanxiu.mail.normalization import render_fanxiu_mail_content

    index = {"40002": {"name": "太初仙玉"}}
    template = "因活动已结束，道友此前拥有的$L_ITEMS$已自动转换为以下道具"
    assert render_fanxiu_mail_content(
        template, [{"key": "L_ITEMS", "value": {"type": 1, "code": 40002, "amount": 44}}], index,
    ) == "因活动已结束，道友此前拥有的太初仙玉x44已自动转换为以下道具"
    assert render_fanxiu_mail_content(
        "$NAME$兑换$NAME$，第$NUM$名", [{"key": "NAME", "value": "云梦试剑"},
                                       {"key": "NAME", "value": "论剑玉"},
                                       {"key": "NUM", "value": 25.0}], index,
    ) == "云梦试剑兑换论剑玉，第25名"
    # Missing parameters are never guessed.
    assert render_fanxiu_mail_content(template, [], index) == template

from types import SimpleNamespace
import pytest
from fastapi import HTTPException
from backend.core.notes import month_titles as m


class Session:
    def __init__(self, rows): self.rows = rows
    def exec(self, query):
        self.params = query.compile().params
        return SimpleNamespace(all=lambda: self.rows)


def test_month_title_uses_owner_month_bounds_and_shared_task(monkeypatch):
    session = Session([SimpleNamespace(title="项目进展", weight=2)])
    def runtime(**kw):
        assert kw["task"] == "month-title"
        return dict(provider="codex-cli", model=None, base_url=None, api_key=None, extra_providers=())
    monkeypatch.setattr(m, "resolve_ai_app_runtime_config", runtime)
    monkeypatch.setattr(m, "chat_with_provider", lambda **kw: {"content": "工程稳定与工作流完善"})
    assert m.generate_month_title(session=session, current_user=SimpleNamespace(id=7), month="2026-12") == "工程稳定与工作流完善"
    assert session.params["user_id_1"] == 7
    assert session.params["start_at_2"] > session.params["start_at_1"]


@pytest.mark.parametrize("month", ["2026-13", "bad", "0000-01"])
def test_invalid_month_rejected(month):
    with pytest.raises(HTTPException):
        m.generate_month_title(session=Session([]), current_user=SimpleNamespace(id=7), month=month)


def test_empty_month_does_not_call_ai(monkeypatch):
    monkeypatch.setattr(m, "resolve_ai_app_runtime_config", lambda **kw: pytest.fail("empty month called AI"))
    with pytest.raises(HTTPException):
        m.generate_month_title(session=Session([]), current_user=SimpleNamespace(id=7), month="2026-11")

from sqlmodel import Session as DbSession, create_engine
from backend.models import User, AppSetting
from backend.core.ai.app_config import (AI_APP_CODEX_DIARY, AI_APP_NOTE_TAXONOMY, save_user_ai_app_config, get_user_ai_app_config, resolve_ai_app_runtime_config)

def test_diary_task_models_share_source_and_survive_config_roundtrip():
    engine = create_engine("sqlite://")
    User.__table__.create(engine)
    AppSetting.__table__.create(engine)
    with DbSession(engine) as session:
        user = User(username="diary-owner", hashed_password="x", is_active=True)
        session.add(user)
        session.commit()
        session.refresh(user)
        save_user_ai_app_config(session, user.id, AI_APP_CODEX_DIARY,
            provider="codex-cli", model="", task_models={"summary": "summary-model", "taxonomy": "taxonomy-model", "month-title": "title-model"})
        assert get_user_ai_app_config(session, user.id, AI_APP_CODEX_DIARY)["task_models"]["month-title"] == "title-model"
        for app, task, expected in [(AI_APP_CODEX_DIARY, None, "summary-model"),
                                    (AI_APP_CODEX_DIARY, "month-title", "title-model"),
                                    (AI_APP_NOTE_TAXONOMY, None, "taxonomy-model")]:
            runtime = resolve_ai_app_runtime_config(session=session, current_user=user, app_id=app, task=task)
            assert runtime["provider"] == "codex-cli"
            assert runtime["model"] == expected


def test_month_metadata_deduplicates_and_bounds_prompt():
    rows = [SimpleNamespace(title="项目" + str(i), weight=i % 3, content="秘密正文" * 1000) for i in range(1000)]
    rows += [rows[-1]] * 4
    result = m.compact_month_metadata(rows, budget=3000)
    import json
    text = json.dumps(result, ensure_ascii=False, separators=(",", ":"))
    assert len(text) <= 3000
    assert "秘密正文" not in text
    assert result["node_count"] == 1004
    assert result["omitted_titles"] > 0
    assert result["topics"][0][result["columns"].index("weight")] == 2


def test_year_uses_cached_months_and_generates_only_missing(monkeypatch):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    stamps = [datetime(2026, n, 1, tzinfo=ZoneInfo("Asia/Shanghai")).timestamp() for n in [1, 2]]
    session = Session(stamps)
    monkeypatch.setattr(m, "read_calendar_titles", lambda *a: {"memos": {"2026-01": "已经总结的一月"}})
    generated, saved = [], []
    def generate(**kw):
        generated.append(kw["month"])
        return "补齐的二月"
    monkeypatch.setattr(m, "generate_month_title", generate)
    monkeypatch.setattr(m, "save_calendar_title", lambda *a: saved.append(a[2:]))
    def ask(s, u, period, records, task):
        assert task == "year-title"
        assert records == [{"month": "2026-01", "title": "已经总结的一月"}, {"month": "2026-02", "title": "补齐的二月"}]
        return "年度主题"
    monkeypatch.setattr(m, "ask_title", ask)
    assert m.generate_year_title(session=session, current_user=SimpleNamespace(id=7), year=2026) == "年度主题"
    assert generated == ["2026-02"]
    assert saved == [("2026-02", "补齐的二月")]


@pytest.mark.parametrize("content", ['```json\n{"title":"月度主题"}\n```', '{"title":"月度主题"}'])
def test_structured_title_outputs_are_parsed(monkeypatch, content):
    monkeypatch.setattr(m, "resolve_ai_app_runtime_config", lambda **kw: dict(provider="codex-cli",model=None,base_url=None,api_key=None,extra_providers=()))
    monkeypatch.setattr(m, "chat_with_provider", lambda **kw: {"content": content})
    assert m.ask_title(None, None, "2026-01", {}, "month-title") == "月度主题"

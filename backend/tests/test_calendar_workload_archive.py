from datetime import datetime
from zoneinfo import ZoneInfo

from sqlmodel import Session, SQLModel, create_engine

from backend.core.codex import sessions as codex
from backend.core.notes.calendar_workload import archive_codex_calendar_workload, calendar_workload
from backend.models import AppSetting, CodexTextCacheTurn, UserDevice


def test_calendar_preserves_existing_codex_totals_without_refresh(tmp_path, monkeypatch):
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(
        engine, tables=[AppSetting.__table__, CodexTextCacheTurn.__table__, UserDevice.__table__],
    )

    def stamp(day, hour=0):
        return datetime(2026, 11, day, hour, tzinfo=ZoneInfo("Asia/Shanghai")).timestamp()

    def forbid_refresh(*args, **kwargs):
        raise AssertionError("Legacy Codex source must never be refreshed")

    def lingnet_workload(directory, *, owner_id):
        assert directory == tmp_path
        return {"day_seconds": {"2026-11-17": 10, "2026-11-18": 300} if owner_id == "7" else {}}

    monkeypatch.setattr(codex, "_ensure_codex_text_cache", forbid_refresh)
    monkeypatch.setattr("lingnet.workload.export_workload", lingnet_workload)
    with Session(engine) as session:
        session.add(UserDevice(entry_id="owned", device_id="device", user_id=7, name="legacy", token=""))
        root = codex.build_remote_codex_cache_root_key("owned", None)
        for index, (start, stop) in enumerate([(stamp(15), stamp(15, 1)), (stamp(17, 23), stamp(18, 1)), (stamp(18), stamp(18, 1))]):
            session.add(CodexTextCacheTurn(root_key=root, thread_id="s", turn_index=index, start_at=start, end_at=stop))
        session.commit()

        browser_cache = {"version": 2, "timezone": "Asia/Shanghai", "devices": {
            "owned": {"days": {"2026-11-16": 200, "2026-11-17": 1800, "2026-11-18": 400}},
            "unowned": {"days": {"2026-11-11": 400}},
        }}
        archive = archive_codex_calendar_workload(session, owner_id=7, browser_cache=browser_cache)
        assert archive_codex_calendar_workload(session, owner_id=7) == archive
        result = calendar_workload(session, owner_id=7, lingnet_directory=tmp_path)
        assert result["day_seconds"] == {
            "2026-11-15": 3600, "2026-11-16": 200, "2026-11-17": 1800, "2026-11-18": 300,
        }
        assert result["codex_history_days"] == ["2026-11-15", "2026-11-16", "2026-11-17"]
        assert calendar_workload(session, owner_id=8, lingnet_directory=tmp_path)["day_seconds"] == {}

        def unavailable(*args, **kwargs):
            raise OSError("Lingnet unavailable")

        monkeypatch.setattr("lingnet.workload.export_workload", unavailable)
        result = calendar_workload(session, owner_id=7, lingnet_directory=tmp_path)
        assert result["lingnet_available"] is False
        assert result["day_seconds"] == archive["devices"]["device"]

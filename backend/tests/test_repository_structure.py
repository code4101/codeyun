"""The directory migration must preserve public identity and state ownership."""
import importlib
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]


def test_core_root_contains_only_shared_foundations():
    assert {p.name for p in (ROOT / "backend/core").glob("*.py")} == {
        "__init__.py", "settings.py", "temp_paths.py",
    }
    assert {p.name for p in (ROOT / "backend/api").glob("*.py")} == {"__init__.py"}


@pytest.mark.parametrize("legacy,owner", [
    ("backend.core.ai_quota_refresh", "backend.core.ai.quota_refresh"),
    ("backend.core.provider_balances", "backend.core.ai.providers.balances"),
    ("backend.core.provider_quota", "backend.core.ai.providers.quota"),
    ("backend.core.hahamodel_usage", "backend.core.ai.providers.hahamodel_usage"),
    ("backend.core.system_ai_resources", "backend.core.ai.system_resources"),
    ("backend.core.china_calendar", "backend.core.reference_data.china_calendar"),
    ("backend.core.trusted_python_runs", "backend.core.devices.trusted_python_runs"),
    ("backend.core.fanxiu_audio_catalog", "backend.core.fanxiu.catalog.audio"),
    ("backend.core.video_study", "backend.core.video.study"),
    ("backend.core.video_study_subtitle_document", "backend.core.video.subtitle_document"),
    ("backend.core.xiaoe_incremental_job", "backend.core.xiaoe.incremental_job"),
    ("backend.core.note_preparation", "backend.core.notes.preparation"),
    ("backend.api.auth", "backend.api.routes.access.auth"),
    ("backend.api.note_sheets", "backend.api.routes.notes.note_sheets"),
    ("backend.api.project_graph_files", "backend.api.routes.project_graph.project_graph_files"),
    ("backend.api.filesystem_http", "backend.api.protocols.filesystem"),
])
def test_legacy_import_and_owner_share_module_and_patches(legacy, owner, monkeypatch):
    canonical = importlib.import_module(owner)
    old = importlib.import_module(legacy)
    assert old is canonical
    parent, name = legacy.rsplit(".", 1)
    assert getattr(importlib.import_module(parent), name) is canonical
    marker = object()
    monkeypatch.setattr(old, "_migration_identity_probe", marker, raising=False)
    assert canonical._migration_identity_probe is marker


def test_public_schema_exports_are_the_domain_classes():
    from backend import models, schemas
    from backend.models.sheets import SheetDocument, generate_sheet_document_id
    from backend.schemas.notes import NoteRead, NoteCategoryPaletteItem

    assert models.SheetDocument is SheetDocument
    assert models.generate_sheet_document_id is generate_sheet_document_id
    assert schemas.NoteRead is NoteRead
    assert schemas.NoteTypePaletteItem is NoteCategoryPaletteItem
    assert models.SQLModel.metadata.tables[SheetDocument.__tablename__] is SheetDocument.__table__


def test_published_attendance_schema_names_survive_relocation():
    for legacy in ("backend.api.attendance", "backend.api.device_control"):
        module = importlib.import_module(legacy)
        for name in ("AttendanceOrderExecuteRequest", "AttendanceOrderRefundDetailRequest"):
            model = getattr(module, name)
            assert model.__module__ == legacy
            assert model.__pydantic_complete__
            assert model.model_json_schema()["title"] == name


def test_private_seed_assets_and_runner_root_remain_outside_public_static():
    from backend.api.routes.personal_data.author_resume import RESUME_SEED_DIR
    from backend.core.xiaoe.incremental_job import REPOSITORY_ROOT

    assert REPOSITORY_ROOT == ROOT
    assert RESUME_SEED_DIR == ROOT / "backend/assets/author_resume"
    assert not RESUME_SEED_DIR.is_relative_to(ROOT / "backend/static")
    assert (RESUME_SEED_DIR / "resume.json").is_file()

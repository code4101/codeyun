"""Core sheet providers work without an HTTP bootstrap or an installed xlsln."""
from pathlib import Path
import os
import subprocess
import sys

import pytest


def _fresh_import(module, *, environment, external_source=None):
    script = '''
import importlib, importlib.abc, importlib.machinery
import sys, threading
from pathlib import Path
module, configured_source = sys.argv[1:]
class BoundaryGuard(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == 'backend.api' or fullname.startswith('backend.api.'):
            raise AssertionError('Core provider imported an HTTP adapter: ' + fullname)
        if fullname == 'xlsln':
            assert configured_source, 'Generic sheet documents must not import attendance'
            assert configured_source in sys.path, 'External provider imported before path bootstrap'
            return importlib.machinery.PathFinder.find_spec(fullname, [configured_source])
sys.meta_path.insert(0, BoundaryGuard())
before = {t.ident for t in threading.enumerate()}
importlib.import_module(module)
if configured_source:
    assert Path(sys.modules['xlsln'].__file__).parent == Path(configured_source) / 'xlsln'
assert {t.ident for t in threading.enumerate()} == before, 'Import started a background worker'
'''
    result = subprocess.run(
        [sys.executable, '-c', script, module, str(external_source or '')],
        cwd=Path(__file__).resolve().parents[2], env=environment,
        capture_output=True, text=True, timeout=30,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.fixture
def isolated_environment(tmp_path):
    return {
        **os.environ,
        'CODEYUN_ENV': 'test', 'CODEYUN_LOAD_DOTENV': '0',
        'CODEYUN_DATA_DIR': str(tmp_path / 'data'),
        'CODEYUN_MACHINE_STATE_DIR': str(tmp_path / 'machine'),
        'KQ_DATABASE_PATH': str(tmp_path / 'attendance.sqlite3'),
        'KQ_RESOURCE_CACHE_ROOT': str(tmp_path / 'resources'),
    }


@pytest.mark.parametrize('module', [
    'backend.core.attendance.sheet_projection',
    'backend.core.attendance.registration_detection',
])
def test_attendance_provider_resolves_configured_source_before_import(module, tmp_path, isolated_environment):
    source = tmp_path / 'external-attendance' / 'src'
    engine = source / 'xlsln' / 'kq5034' / 'engine'
    engine.mkdir(parents=True)
    for package in (source / 'xlsln', engine.parent, engine):
        (package / '__init__.py').write_text('', encoding='utf-8')
    (engine / 'monthly_template_rules.py').write_text('''
NOTE_SHEET_REGISTRATION_FROZEN_AT_COLUMN = 'frozen_at'
NOTE_SHEET_REGISTRATION_TRACKING_DEADLINE_COLUMN = 'deadline'
NOTE_SHEET_REGISTRATION_TRACKING_GROUP_COLUMN = 'group'
NOTE_SHEET_REGISTRATION_TRACKING_STATUS_COLUMN = 'status'
NOTE_SHEET_REGISTRATION_SEQUENCE_COLUMN = 'sequence'
def _attendance_row_has_completion(*args, **kwargs): pass
def _find_attendance_column_index(*args, **kwargs): pass
def _format_attendance_date_serial(*args, **kwargs): pass
def _order_active_attendance_summary_rows(*args, **kwargs): pass
''', encoding='utf-8')
    (engine / 'summary_rows.py').write_text(
        'def realign_summary_entity_rows(*args, **kwargs): pass\n', encoding='utf-8',
    )
    isolated_environment['KQ_XLPROJECT_ROOT'] = str(source.parent)
    _fresh_import(module, environment=isolated_environment, external_source=source)


def test_generic_sheet_document_needs_neither_attendance_nor_http(isolated_environment):
    _fresh_import('backend.core.notes.sheet_document', environment=isolated_environment)


def test_legacy_exports_keep_same_provider_objects():
    from backend.api.routes.notes import note_sheets
    from backend.core.notes import sheet_document
    from backend.core.attendance import sheet_projection, registration_detection

    assert note_sheets._insert_document_column is sheet_document.insert_document_column
    assert note_sheets._replace_document_data_rows is sheet_document.replace_document_data_rows
    assert note_sheets._set_attendance_summary_row_completed is sheet_projection.set_attendance_summary_row_completed
    assert note_sheets.NoteSheetRegistrationUserIdDetectionCandidate is registration_detection.NoteSheetRegistrationUserIdDetectionCandidate
    assert note_sheets._build_registration_user_id_detection_candidates is registration_detection.build_registration_user_id_detection_candidates

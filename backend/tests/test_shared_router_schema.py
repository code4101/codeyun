"""Shared domain DTOs remain valid when their HTTP adapters are assembled together."""
import os
from pathlib import Path
import subprocess
import sys


def test_shared_router_schema_resolves_without_starting_business_runtime(tmp_path):
    # A fresh process avoids passing because another test already loaded a model
    # or rebuilt its forward references. Only router assembly runs, no lifespan.
    code = r'''
import json, socket, sqlite3, subprocess, threading
from contextlib import ExitStack
from unittest.mock import patch
from fastapi import FastAPI
from sqlalchemy.engine import Engine

def reject(*args, **kwargs):
    raise AssertionError('schema generation must not perform business I/O')

class RejectProcess(subprocess.Popen):
    def __init__(self, *args, **kwargs):
        reject()

with ExitStack() as guards:
    for owner, name in [(threading.Thread, 'start'), (sqlite3, 'connect'),
                        (Engine, 'connect'), (socket.socket, 'connect')]:
        guards.enter_context(patch.object(owner, name, reject))
    guards.enter_context(patch.object(subprocess, 'Popen', RejectProcess))
    from backend.api import auth, device, device_entries, filesystem
    from backend.api import codex_sessions, attendance, note_sheets

    app = FastAPI()
    for module, prefix in [(auth, '/api/auth'), (device, '/api/devices'),
                           (device_entries, '/api/device-entries'),
                           (filesystem, '/api/fs'), (codex_sessions, '/api/codex'),
                           (attendance, '/api/attendance'), (note_sheets, '/api/note-sheets')]:
        app.include_router(module.router, prefix=prefix)
    schema = app.openapi()
    # Also reject values that can only exist in Python, rather than an OpenAPI document.
    schema = json.loads(json.dumps(schema))

    def walk(value):
        if isinstance(value, dict):
            reference = value.get('$ref')
            if reference and reference.startswith('#/'):
                target = schema
                for part in reference[2:].split('/'):
                    target = target[part.replace('~1', '/').replace('~0', '~')]
                assert isinstance(target, dict), reference
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)
    walk(schema)

    def success_model(path, method='get'):
        return schema['paths'][path][method]['responses']['200']['content']['application/json']['schema']

    # A single shared DTO must be referenced from both local and device routes.
    assert success_model('/api/codex/daily-summary/runs', 'post') == success_model(
        '/api/device-entries/{entry_id}/codex/daily-summary/runs', 'post')
    assert success_model('/api/note-sheets/sheets/{sheet_id}') == {
        '$ref': '#/components/schemas/NoteSheetDetailResponse'}
    schemas = schema['components']['schemas']
    assert {'NoteSheetPaginationResponse', 'NoteSheetDetailResponse',
            'AttendanceWjxDataSheetLocation', 'CodexDailySummaryRunRead'} <= schemas.keys()
    pagination = schemas['NoteSheetDetailResponse']['properties']['pagination']
    assert {'$ref': '#/components/schemas/NoteSheetPaginationResponse'} in pagination['anyOf']
    assert success_model('/api/attendance/wjx-data/sheet') == {
        '$ref': '#/components/schemas/AttendanceWjxDataSheetLocation'}
'''
    completed = subprocess.run(
        [sys.executable, "-c", code],
        cwd=Path(__file__).resolve().parents[2],
        env={**os.environ, "CODEYUN_DATA_DIR": str(tmp_path / "data"),
             "CODEYUN_MACHINE_STATE_DIR": str(tmp_path / "machine"),
             "CODEYUN_ENV": "test", "CODEYUN_LOAD_DOTENV": "0"},
        capture_output=True, text=True, timeout=60,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr

from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime
from hashlib import sha256
from http.client import HTTPConnection
import json
import os
import re
import secrets
import socket
from threading import Thread
import time
from types import SimpleNamespace
from urllib.parse import quote, urlencode

from fastapi import Depends, FastAPI, Request
from fastapi.responses import Response, StreamingResponse
from PIL import Image
import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, select
import uvicorn
from websockets.exceptions import ConnectionClosed, InvalidStatus
from websockets.sync.client import connect

from backend.api.routes.access import access as access_api
from backend.api.routes.admin import admin_downloads as downloads_api
from backend.api.routes.finance import freebill as freebill_api
from backend.api.routes.finance.freebill import INTERPRET_RULE_STATE_MEDIA_TYPE, router as freebill_router
from backend.api.routes.library import pdf_documents as pdf_api
from backend.api.routes.library import linux_do_books as ebooks_api
from backend.api.routes.library import skill_books as skill_books_api
from backend.api.routes.music import music_tools as music_api
from backend.api.routes.music.music_tools import MUSIC_FILE_MEDIA_TYPE, router as music_router
from backend.api.routes.notes import notes as notes_api
from backend.api.routes.notes import notes_preparation as preparation_api
from backend.api.routes.personal_data import author_resume as resume_api
from backend.api.routes.pokemon_tcg import pokemon_tcg as tcg_api
from backend.api.routes.reference_data import common_sites as sites_api
from backend.api.routes.resources import resources as account_usage_api
from backend.api.routes.video import video_study as video_api
from backend.api.routes.zaohua.zaohua import router as zaohua_router
from backend.core.access import auth
from backend.core.access.feature_access_events import FEATURE_ACCESS_REVISION_ROOM, broadcast_feature_access_revision
from backend.core.access.feature_access import save_feature_access_policy_overrides
from backend.core.codex import weekly_quota
from backend.core.freebill import core as freebill_core, dataset
from backend.core.freebill import open_score_library
from backend.core.library import storage as library_storage
from backend.core.music import service as music_service
from backend.core.notes import guest as notes_guest
from backend.core.notes.semantics import build_note_category_palette_setting_key, build_note_type_palette_setting_key
from backend.core.paper_research import authors as paper_authors_api
from backend.core.paper_research import discovery as papers_api
from backend.core.paper_research import paper_faq as paper_faq_api, papers as paper_files_api
from backend.core.paper_research import paper_analysis as paper_analysis_api
from backend.core.paper_research import paper_highlights as paper_highlights_api
from backend.core.resources import admin_downloads as bundles
from backend.core.resources import account_usage as account_usage_core
from backend.core.video import library as video_library, local_series as video_local_series
from backend.core.video import study as video_study
from backend.core.zaohua.catalog import get_zaohua_catalog_path
from backend.models import (
    AppSetting, FeatureAccessPolicy, GraphResource, LibraryBookAsset, LibraryBookPlacement, LibraryReadingState,
    NoteEdge, NoteNode, PdfDocument,
    PdfBookshelfPlacement, PdfLibraryBookshelf, PokemonTcgCardRecord, ResourceAccessGrant, ResourceIdentity,
    SheetDocument, SheetPageSnapshot, User, WorkbookDocument,
)
from scripts.deploy import node_web_candidate as candidate
from scripts.deploy.node_web_release import (
    ACCESS_CONTEXT_URL, ACCESS_EVENTS_URL, ACCESS_REVISION_URL, ACCOUNT_USAGE_URL, EBOOK_LIST_URL, GUIDE_URL,
    HttpProbe, OPEN_SCORES_URL, OPEN_SCORE_HEADER, OPEN_SCORE_MISSING, ZAOHUA_FURNACES_HEADER, ZAOHUA_FURNACES_URL,
    FREEBILL_BRANCH_RECORDS_URL, FREEBILL_DASHBOARD_HEADER, FREEBILL_DASHBOARD_PROGRAM_URL, FREEBILL_DASHBOARD_URL,
    FREEBILL_FILTERS_HEADER, FREEBILL_FILTERS_URL, FREEBILL_RECORDS_HEADER, FREEBILL_RECORDS_URL,
    FREEBILL_RULES_HEADER, FREEBILL_RULES_URL,
    ADMIN_DOWNLOAD_CATALOG_URL, ADMIN_DOWNLOAD_HEADER, ADMIN_DOWNLOAD_METADATA_URL, admin_download_baselines,
    AUTHOR_RESUME_HEADER, AUTHOR_RESUME_URL, author_resume_baselines,
    CALENDAR_MEMOS_URL, CALENDAR_SUMMARY_HEADER, CALENDAR_SUMMARY_PROBE, CALENDAR_SUMMARY_URL,
    CODEX_WEEKLY_QUOTA_URL, COMMON_SITE_LOGO_PROBE, NOTE_CATEGORY_PALETTE_URLS,
    JOB_EXPORT_URL, PAPER_AUTHOR_SEARCH_URL, PAPER_DISCOVERY_HEADER, PAPER_DISCOVERY_URL, PREPARATION_OVERVIEW_URL,
    SKILL_BOOK_READING_URL,
    TCG_CARDS_URL, TCG_CATALOG_HEADER, TCG_IMAGE_HEADER, TCG_IMAGE_PREFIX, TCG_META_URL,
    local_http_baseline, release_content,
)


@contextmanager
def serve(app, port=0):
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(('127.0.0.1', port))
        port = listener.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, log_level='error', access_log=False))
        thread = Thread(target=server.run, kwargs={'sockets': [listener]}, daemon=True)
        thread.start()
        try:
            until = time.monotonic() + 5
            while not server.started and thread.is_alive() and time.monotonic() < until:
                time.sleep(0.02)
            assert server.started
            yield port
        finally:
            server.should_exit = True
            thread.join(timeout=5)
            assert not thread.is_alive()


def http(port, method, path, **kwargs):
    conn = HTTPConnection('127.0.0.1', port, timeout=5)
    try:
        conn.request(method, path, **kwargs)
        response = conn.getresponse()
        return response.status, response.headers, response.read()
    finally:
        conn.close()


def test_calendar_workload_node_projection_matches_python_and_isolates_accounts(monkeypatch):
    monkeypatch.setattr(auth, 'SECRET_KEY', secrets.token_hex(32))
    from backend.core.settings import get_settings

    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    User.__table__.create(engine)
    AppSetting.__table__.create(engine)
    with Session(engine) as session:
        member = User(username='calendar-fixture', hashed_password='unused', is_active=True)
        other = User(username='calendar-other', hashed_password='unused', is_active=True)
        session.add_all([member, other])
        session.flush()
        member_id = member.id
        credentials = {'Authorization': f'Bearer {auth.create_user_access_token(member)}'}
        other_credentials = {'Authorization': f'Bearer {auth.create_user_access_token(other)}'}
        session.add(AppSetting(
            key=f'notes.calendar.codex-workload-archive.v1:{member_id}',
            value={'devices': {'one': {'2026-11-17': 90, '2026-11-15': 30},
                               'two': {'2026-11-17': 10}}},
        ))
        session.commit()

    def sessions():
        with Session(engine) as session:
            yield session

    def export_workload(directory, *, owner_id):
        assert directory == get_settings().data_dir / 'lingnet'
        if owner_id == str(member_id):
            return {'day_seconds': {'2026-11-17': 50, '2026-11-18': 200}}
        raise OSError('fixture provider unavailable')

    monkeypatch.setattr('lingnet.workload.export_workload', export_workload)
    app = FastAPI()
    path = '/api/notes/calendar/workload'
    app.add_api_route(path, notes_api.get_calendar_workload)
    app.dependency_overrides[auth.get_session] = sessions
    native = 'X-CodeYun-Calendar-Workload'
    private_headers = {**credentials, 'Accept': notes_api.CALENDAR_WORKLOAD_MEDIA_TYPE}
    revision, _ = release_content(candidate.ROOT)
    node = candidate.node_script_command(candidate.ROOT / candidate.SERVER_FILE)[0]
    with serve(app) as upstream:
        release = candidate.SlotRelease(revision, node, {}, python_port=upstream, default_api=True)
        with socket.socket() as address:
            address.bind(('127.0.0.1', 0))
            port = address.getsockname()[1]
        worker = candidate.start_worker(release, candidate.ROOT, port)
        try:
            original = http(upstream, 'GET', path, headers=credentials)
            assert original[0] == 200
            payload = json.loads(original[2])
            assert payload == {
                'source': 'calendar', 'timezone': 'Asia/Shanghai',
                'day_seconds': {'2026-11-15': 30, '2026-11-17': 100, '2026-11-18': 200},
                'codex_history_days': ['2026-11-15', '2026-11-17'], 'lingnet_available': True,
            }
            split = http(upstream, 'GET', path, headers=private_headers)
            assert split[1]['Content-Type'] == notes_api.CALENDAR_WORKLOAD_MEDIA_TYPE
            assert json.loads(split[2])['lingnet_day_seconds']['2026-11-17'] == 50
            forwarded = {**private_headers, 'Host': 'example.test', 'X-Forwarded-Proto': 'https'}
            assert http(upstream, 'GET', path, headers=forwarded)[2] == original[2]
            for headers in (credentials, forwarded):
                projected = http(port, 'GET', path, headers=headers)
                assert projected[0] == 200 and json.loads(projected[2]) == payload
                assert projected[1][native] == 'typescript'
                assert projected[1].get_all('Content-Type') == ['application/json']
                assert projected[1].get_all('Cache-Control') == ['private, no-store']

            other_result = http(port, 'GET', path, headers=other_credentials)
            assert other_result[1][native] == 'typescript'
            assert json.loads(other_result[2]) == {
                **payload, 'day_seconds': {}, 'codex_history_days': [], 'lingnet_available': False,
            }
            assert http(port, 'POST', path, headers=credentials)[0] == 405
            monkeypatch.setattr(notes_api, 'NOTES_SNAPSHOT_MAX_BYTES', 1)
            fallback = http(port, 'GET', path, headers=credentials)
            assert fallback[0] == 200 and json.loads(fallback[2]) == payload
            assert native not in fallback[1]

            unauthorized = http(port, 'GET', path)
            assert unauthorized[0] == 401 and unauthorized[1]['WWW-Authenticate'] == 'Bearer'
            assert native not in unauthorized[1]
            denied_probe = local_http_baseline(path, {401}, port=upstream)
            assert denied_probe.www_authenticate == 'Bearer'
            candidate.verify_http(port, revision, {path: denied_probe})
            with pytest.raises(RuntimeError, match='authentication challenge differs'):
                candidate.verify_http(port, revision, {path: replace(denied_probe, www_authenticate='')})
            with Session(engine) as session:
                session.get(User, member_id).is_active = False
                session.commit()
            denied = http(upstream, 'GET', path, headers=credentials)
            rejected = http(port, 'GET', path, headers=credentials)
            assert rejected[0] == denied[0] == 400 and rejected[2] == denied[2]
            assert native not in rejected[1]
        finally:
            candidate.stop_worker(worker)


def test_calendar_memos_node_reads_match_python_guest_legacy_and_writes(monkeypatch, tmp_path):
    monkeypatch.setattr(auth, 'SECRET_KEY', secrets.token_hex(32))
    engine = create_engine(f'sqlite:///{(tmp_path / "notes.sqlite").as_posix()}')
    User.__table__.create(engine)
    AppSetting.__table__.create(engine)
    with Session(engine) as session:
        member = User(username='memo-member', hashed_password='unused', is_active=True)
        guest = User(username=notes_guest.GUEST_NOTES_USERNAME, nickname=notes_guest.GUEST_NOTES_NICKNAME,
                     password_plain='not-login', hashed_password='unused', is_active=True)
        other = User(username='memo-other', hashed_password='unused', is_active=True)
        session.add_all([member, guest, other])
        session.flush()
        member_id = member.id
        credentials = {'Authorization': f'Bearer {auth.create_user_access_token(member)}'}
        other_credentials = {'Authorization': f'Bearer {auth.create_user_access_token(other)}'}
        key = f'note.calendar.year_month_memos.user.{member_id}'
        session.add_all([
            AppSetting(key=key, value={
                'version': 1,
                'memos': {'2026-01': ' \x1c' + '🪐' * 201 + '\x85', '2026-02': '旧值', '2026-02 ': ' 新值 ',
                          '2026-99': ' 旧日期 ', '2026-03': None, '2026-04': '\x1f', 'invalid': ''},
                'year_titles': {'2026 ': '旧标题', '2026': ' 新标题 ', '2027': '🌌' * 81, '2028': '\ufeff保留'},
            }, updated_at=7.5),
            AppSetting(key=f'note.calendar.year_month_memos.user.{guest.id}',
                       value=json.dumps({'2023-12': ' 游客备忘 ', '2023': ' 游客年标题 '}), updated_at=4),
            AppSetting(key=notes_guest.GUEST_NOTES_SEED_SETTING_KEY, value={'version': notes_guest.GUEST_NOTES_SEED_VERSION}),
        ])
        session.commit()

    def sessions():
        with Session(engine) as session:
            yield session

    app = FastAPI()
    app.add_api_route(CALENDAR_MEMOS_URL, notes_api.get_calendar_year_month_memos, methods=['GET'],
                      response_model=notes_api.CalendarYearMonthMemosRead)
    app.add_api_route(CALENDAR_MEMOS_URL, notes_api.update_calendar_year_month_memos, methods=['PUT'],
                      response_model=notes_api.CalendarYearMonthMemosRead)
    app.dependency_overrides[auth.get_session] = sessions

    @app.get('/api/auth/me')
    def current_user(user=Depends(auth.get_current_active_user)):
        return {'id': user.id, 'username': user.username}

    native = 'X-CodeYun-Calendar-Memos'
    path = CALENDAR_MEMOS_URL
    revision, _ = release_content(candidate.ROOT)
    node = candidate.node_script_command(candidate.ROOT / candidate.SERVER_FILE)[0]
    with serve(app) as upstream:
        release = candidate.SlotRelease(revision, node, {}, python_port=upstream, default_api=True,
                                        notes_sqlite=str(tmp_path / 'notes.sqlite'))
        with socket.socket() as address:
            address.bind(('127.0.0.1', 0))
            port = address.getsockname()[1]
        worker = candidate.start_worker(release, candidate.ROOT, port)
        try:
            def compare(headers, status=200, projected=True, sqlite=False):
                original = http(upstream, 'GET', path, headers=headers)
                actual = http(port, 'GET', path, headers=headers)
                assert actual[0] == original[0] == status
                assert json.loads(actual[2]) == json.loads(original[2])
                assert actual[1].get(native) == ('typescript' if projected else None)
                assert actual[1].get('X-CodeYun-Calendar-Memos-Storage') == ('sqlite' if sqlite else None)
                assert actual[1].get_all('Content-Type') == ['application/json']
                return json.loads(actual[2])

            expected = compare(credentials)
            assert expected == {
                'memos': {'2026-01': '🪐' * 200, '2026-02': '新值', '2026-99': '旧日期'},
                'year_titles': {'2026': '新标题', '2027': '🌌' * 80, '2028': '\ufeff保留'}, 'updated_at': 7.5,
            }
            assert compare({}) == {
                'memos': {'2023-12': '游客备忘'}, 'year_titles': {'2023': '游客年标题'}, 'updated_at': 4,
            }
            assert compare(other_credentials, sqlite=True) == {'memos': {}, 'year_titles': {}, 'updated_at': None}
            compare({'Authorization': 'Bearer invalid'}, status=401, projected=False)
            snapshot_headers = {**credentials, 'Accept': notes_api.CALENDAR_MEMOS_MEDIA_TYPE}
            assert http(upstream, 'GET', path, headers=snapshot_headers)[1]['Content-Type'] == notes_api.CALENDAR_MEMOS_MEDIA_TYPE
            forwarded = {**snapshot_headers, 'Host': 'example.test', 'X-Forwarded-Proto': 'https'}
            assert compare(forwarded) == expected

            response = http(port, 'PUT', path, headers={**credentials, 'Content-Type': 'application/json'},
                            body=json.dumps({'memos': {'2026-11': ' revised '}}))
            assert response[0] == 200 and native not in response[1]
            saved = compare(credentials, sqlite=True)
            assert saved == json.loads(response[2])
            assert saved['memos'] == {'2026-11': 'revised'}
            assert saved['year_titles'] == expected['year_titles']

            with Session(engine) as session:
                session.get(AppSetting, key).value = {'２０２６-１２': '旧日期', '2026-10': True}
                session.commit()
            assert compare(credentials, projected=False)['memos'] == {'２０２６-１２': '旧日期', '2026-10': 'True'}
            with Session(engine) as session:
                session.get(User, member_id).is_active = False
                session.commit()
            compare(credentials, status=400, projected=False)
        finally:
            candidate.stop_worker(worker)


def test_calendar_summary_node_compacts_and_deduplicates_authorized_buckets(monkeypatch, tmp_path):
    monkeypatch.setattr(auth, 'SECRET_KEY', secrets.token_hex(32))
    engine = create_engine(f'sqlite:///{(tmp_path / "summary.sqlite").as_posix()}')
    for table in (User.__table__, AppSetting.__table__, NoteNode.__table__):
        table.create(engine)
    with Session(engine) as session:
        member = User(username='summary-member', hashed_password='unused', is_active=True)
        other = User(username='summary-other', hashed_password='unused', is_active=True)
        guest = User(username=notes_guest.GUEST_NOTES_USERNAME, nickname=notes_guest.GUEST_NOTES_NICKNAME,
                     password_plain='not-login', hashed_password='unused', is_active=True)
        session.add_all([member, other, guest])
        session.flush()
        member_id = member.id
        credentials = {'Authorization': f'Bearer {auth.create_user_access_token(member)}'}
        other_credentials = {'Authorization': f'Bearer {auth.create_user_access_token(other)}'}
        session.add_all([
            NoteNode(id='summary-a', numeric_id=301, user_id=member.id, title='样本 A', start_at=10, weight=2,
                     custom_fields=[['source_kind', 'string', 'day'], ['__completion_progress_expr', 'string', '2/3'],
                                    ['__anchor_rgb', 'string', '#112233'], ['payload', 'json', {'sample': 1}]]),
            NoteNode(id='summary-b', numeric_id=302, user_id=member.id, title='样本 B', start_at=20),
            NoteNode(id='summary-other', numeric_id=303, user_id=other.id, title='另一个账号', start_at=15),
            AppSetting(key=notes_guest.GUEST_NOTES_SEED_SETTING_KEY, value={'version': notes_guest.GUEST_NOTES_SEED_VERSION}),
        ])
        session.commit()

    def sessions():
        with Session(engine) as session:
            yield session

    app = FastAPI()
    app.add_api_route(CALENDAR_SUMMARY_URL, notes_api.query_note_calendar_summary, methods=['POST'],
                      response_model=notes_api.NoteCalendarSummaryResponse)
    app.dependency_overrides[auth.get_session] = sessions
    revision, _ = release_content(candidate.ROOT)
    node = candidate.node_script_command(candidate.ROOT / candidate.SERVER_FILE)[0]
    path = CALENDAR_SUMMARY_URL
    payload = json.loads(CALENDAR_SUMMARY_PROBE)
    payload['query']['program']['select']['rules'][0]['matcher']['values'] = [0, 30]
    bucket = {'key': 'period', 'start_at': 0, 'end_at': 30, 'exclude_ids': [302]}
    payload['buckets'] = [bucket, bucket]

    def send(port, headers, body=payload):
        return http(port, 'POST', path, headers={'Content-Type': 'application/json', **headers}, body=json.dumps(body))

    with serve(app) as upstream:
        release = candidate.SlotRelease(revision, node, {}, python_port=upstream, default_api=True)
        with socket.socket() as address:
            address.bind(('127.0.0.1', 0))
            port = address.getsockname()[1]
        worker = candidate.start_worker(release, candidate.ROOT, port)
        try:
            def compare(headers, body=payload, status=200, projected=True):
                baseline = send(upstream, headers, body)
                actual = send(port, headers, body)
                assert actual[0] == baseline[0] == status
                assert json.loads(actual[2]) == json.loads(baseline[2])
                assert actual[1].get(CALENDAR_SUMMARY_HEADER) == ('typescript' if projected else None)
                return json.loads(actual[2])

            full = compare(credentials)
            assert full['total_nodes'] == 2 and len(full['buckets']) == 2
            assert [note['id'] for note in full['nodes']] == [301]
            assert full['nodes'][0]['custom_fields'][-1][0] == 'payload'
            compact = compare(credentials, {**payload, 'compact': True, 'include_flat_nodes': False})
            assert compact['nodes'] == []
            card = compact['buckets'][0]['nodes'][0]
            assert {row[0] for row in card['custom_fields']} == {
                'source_kind', '__completion_progress_expr', '__anchor_rgb',
            }
            assert card['completion_progress'] == pytest.approx(2 / 3)
            assert [note['id'] for note in compare(other_credentials)['nodes']] == [303]
            assert compare({})['total_nodes'] == 0
            compare({'Authorization': 'Bearer invalid'}, status=401, projected=False)
            compare(credentials, {}, status=422, projected=False)
            compare(credentials, {**payload, 'query': {}}, status=400, projected=False)
            assert http(port, 'GET', path, headers=credentials)[0] == 405

            private_headers = {**credentials, 'Accept': notes_api.CALENDAR_SUMMARY_MEDIA_TYPE}
            assert send(upstream, private_headers)[1]['Content-Type'] == notes_api.CALENDAR_SUMMARY_MEDIA_TYPE
            forwarded = {**private_headers, 'Host': 'codeyun.test', 'X-Forwarded-Proto': 'https'}
            assert send(upstream, forwarded)[1]['Content-Type'] == 'application/json'
            assert json.loads(send(port, forwarded)[2]) == full

            with monkeypatch.context() as scoped:
                scoped.setattr(notes_api, 'NOTES_SNAPSHOT_MAX_BYTES', 1)
                assert compare(credentials, projected=False) == full
            with Session(engine) as session:
                session.get(NoteNode, 'summary-a').custom_fields = [['payload', 'json', {'legacy': 2**53 + 1}]]
                session.commit()
            assert compare(credentials, projected=False)['nodes'][0]['custom_fields'][0][2]['legacy'] == 2**53 + 1
            with Session(engine) as session:
                session.get(User, member_id).is_active = False
                session.commit()
            compare(credentials, status=400, projected=False)
        finally:
            candidate.stop_worker(worker)


def test_paper_discovery_node_uses_current_reading_list_and_permissions(monkeypatch, tmp_path):
    monkeypatch.setattr(auth, 'SECRET_KEY', secrets.token_hex(32))
    monkeypatch.setattr(papers_api, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    rows = [
        {'id': 'main', 'mine': True, 'title': '主论文'},
        {'id': 'citation', 'mine': False, 'cited_by': [{'id': 'main'}]},
    ]

    def write_catalog():
        # Match the publisher's atomic replacement of the index.
        path = tmp_path / 'index.tmp'
        path.write_text(json.dumps({'items': rows}), encoding='utf-8')
        path.replace(tmp_path / 'discovery-index.json')

    write_catalog()
    engine = create_engine(f'sqlite:///{(tmp_path / "paper.sqlite").as_posix()}')
    for table in (User, AppSetting, FeatureAccessPolicy):
        table.__table__.create(engine)
    with Session(engine) as session:
        owner = User(username='discovery-owner', hashed_password='unused', is_active=True, is_superuser=True)
        reader = User(username='discovery-reader', hashed_password='unused', is_active=True, is_superuser=True)
        session.add_all([owner, reader])
        session.flush()
        owner_id = owner.id
        owner_headers = {'Authorization': f'Bearer {auth.create_user_access_token(owner)}'}
        reader_headers = {'Authorization': f'Bearer {auth.create_user_access_token(reader)}'}
        session.commit()

    def sessions():
        with Session(engine) as session:
            yield session

    app = FastAPI()
    app.include_router(papers_api.router, prefix='/api/paper-research')
    app.add_api_route(ACCESS_CONTEXT_URL, access_api.get_access_context)
    app.dependency_overrides[auth.get_session] = sessions
    discovery_reads = 0
    access_available = True

    @app.middleware('http')
    async def track_paper_requests(request: Request, call_next):
        nonlocal discovery_reads
        if request.url.path == PAPER_DISCOVERY_URL:
            discovery_reads += 1
        if request.url.path == ACCESS_CONTEXT_URL and not access_available:
            return Response(status_code=503)
        return await call_next(request)

    revision, _ = release_content(candidate.ROOT)
    node = candidate.node_script_command(candidate.ROOT / candidate.SERVER_FILE)[0]
    with serve(app) as upstream:
        release = candidate.SlotRelease(revision, node, {}, python_port=upstream, default_api=True,
                                        paper_discovery_root=str(tmp_path))
        with socket.socket() as address:
            address.bind(('127.0.0.1', 0))
            port = address.getsockname()[1]
        worker = candidate.start_worker(release, candidate.ROOT, port)
        try:
            def compare(headers, query='', *, status=200, projected=True):
                path = PAPER_DISCOVERY_URL + query
                baseline = http(upstream, 'GET', path, headers=headers)
                previous_reads = discovery_reads
                actual = http(port, 'GET', path, headers=headers)
                assert actual[0] == baseline[0] == status
                assert actual[1].get('WWW-Authenticate') == baseline[1].get('WWW-Authenticate')
                assert actual[1].get(PAPER_DISCOVERY_HEADER) == ('typescript' if projected else None)
                assert actual[1].get_content_type() == 'application/json'
                assert json.loads(actual[2]) == json.loads(baseline[2])
                assert discovery_reads - previous_reads == (0 if projected else 1)
                return json.loads(actual[2])

            assert compare(owner_headers)['counts'] == {'mine': 1, 'references': 1}
            assert compare(owner_headers, '?group=invalid&group=references')['items'][0]['id'] == 'citation'
            compare(owner_headers, '?group=invalid', status=422, projected=False)
            compare({'Authorization': 'Bearer invalid'}, status=401, projected=False)
            compare({}, status=403, projected=False)
            forwarded = {**owner_headers, 'Host': 'codeyun.test', 'X-Forwarded-Proto': 'https'}
            assert compare(forwarded)['counts'] == {'mine': 1, 'references': 1}

            status, headers, _ = http(port, 'PUT', f'{PAPER_DISCOVERY_URL}/citation/membership',
                                      headers={**owner_headers, 'Content-Type': 'application/json'},
                                      body='{"mine":true}')
            assert status == 200 and headers.get(PAPER_DISCOVERY_HEADER) is None
            assert [row['id'] for row in compare(owner_headers, '?group=mine')['items']] == ['main', 'citation']
            assert [row['id'] for row in compare(reader_headers, '?group=mine')['items']] == ['main']

            rows.append({'id': 'another', 'mine': False})
            write_catalog()
            assert compare(owner_headers)['counts'] == {'mine': 2, 'references': 1}
            access_available = False
            compare(owner_headers, projected=False)
            access_available = True
            rows[0]['meta'] = {'legacy': 2**53 + 1}
            write_catalog()
            assert compare(owner_headers, projected=False)['items'][0]['meta']['legacy'] == 2**53 + 1
            with Session(engine) as session:
                session.get(User, owner_id).is_superuser = False
                save_feature_access_policy_overrides(session, subject_type='user', subject_user_id=owner_id,
                                                     overrides={'paper-research.papers': 'deny'})
                session.commit()
            compare(owner_headers, status=403, projected=False)
        finally:
            candidate.stop_worker(worker)
            engine.dispose()


def test_author_directory_node_ranks_the_authorized_snapshot(monkeypatch, tmp_path):
    monkeypatch.setattr(auth, 'SECRET_KEY', secrets.token_hex(32))
    monkeypatch.setattr(paper_authors_api, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    engine = create_engine(f'sqlite:///{(tmp_path / "accounts.sqlite").as_posix()}')
    for table in (User, AppSetting, FeatureAccessPolicy):
        table.__table__.create(engine)
    with Session(engine) as session:
        reader = User(username='author-directory-reader', hashed_password='unused', is_active=True)
        session.add(reader)
        session.flush()
        reader_id = reader.id
        credentials = {'Authorization': f'Bearer {auth.create_user_access_token(reader)}'}
        save_feature_access_policy_overrides(session, subject_type='user', subject_user_id=reader_id,
                                             overrides={'paper-research': 'allow', 'paper-research.papers': 'allow'})
        session.commit()

    def sessions():
        with Session(engine) as session:
            yield session

    app = FastAPI()
    app.include_router(paper_authors_api.router, prefix='/api/paper-research')
    app.dependency_overrides[auth.get_session] = sessions
    path = PAPER_AUTHOR_SEARCH_URL
    media_type = paper_authors_api.AUTHOR_SEARCH_MEDIA_TYPE
    native = 'X-CodeYun-Paper-Author-Search'
    supports_snapshot = True

    @app.middleware('http')
    async def previous_backend(request, call_next):
        if not supports_snapshot and request.headers.get('accept') == media_type:
            request.scope['headers'] = [(key, value) for key, value in request.scope['headers'] if key != b'accept']
            request = Request(request.scope, request.receive)
        return await call_next(request)

    revision, _ = release_content(candidate.ROOT)
    node = candidate.node_script_command(candidate.ROOT / candidate.SERVER_FILE)[0]
    with serve(app) as upstream:
        release = candidate.SlotRelease(revision, node, {}, python_port=upstream, default_api=True)
        with socket.socket() as address:
            address.bind(('127.0.0.1', 0))
            port = address.getsockname()[1]
        worker = candidate.start_worker(release, candidate.ROOT, port)
        try:
            def compare(query='', *, request_headers=credentials, status=200, projected=True):
                expected = http(upstream, 'GET', path + query, headers=request_headers)
                actual = http(port, 'GET', path + query, headers=request_headers)
                assert actual[0] == expected[0] == status
                assert json.loads(actual[2]) == json.loads(expected[2])
                assert actual[1].get('WWW-Authenticate') == expected[1].get('WWW-Authenticate')
                assert actual[1].get(native) == ('typescript' if projected else None)
                if projected:
                    assert actual[1].get_all('Content-Type') == ['application/json']
                    assert actual[1].get_all('Cache-Control') == ['private, no-store']
                return json.loads(actual[2])

            compare(request_headers={}, status=403, projected=False)
            compare(request_headers={'Authorization': 'Bearer invalid'}, status=401, projected=False)
            assert not paper_authors_api.store().path.exists()

            first = compare('?limit=200')
            ordered = list(first['items'])
            while len(ordered) < first['total']:
                page = compare(f'?limit=200&offset={len(ordered)}')
                assert page['items'] and page['total'] == first['total']
                ordered.extend(page['items'])
            assert len({author['id'] for author in ordered}) == first['total']

            for filters in (
                {'q': '吴伟铭'}, {'q': ' Wéi-ming '}, {'q': 'browsergym'}, {'q': '0009-0007-6023-3155'},
                {'q': 'ß'}, {'q': '😀'}, {'affiliation': ' '}, {'affiliation': '南京大学', 'paper': 'osworld-2'},
                {'paper': 'mind2web-2', 'limit': 2, 'offset': 2},
            ):
                compare('?' + urlencode(filters))
            assert compare('?q=wrong&q=REIGN12')['items'][0]['id'] == 'jingcheng-hu-deepseek'
            for invalid in ('?limit=201', '?offset=-1', '?' + urlencode({'q': '\U0001f600' * 121})):
                compare(invalid, status=422, projected=False)
            assert compare(f'?offset={2**53 + 1}', projected=False)['offset'] == 2**53 + 1
            with monkeypatch.context() as compatibility:
                compatibility.setattr(paper_authors_api, 'AUTHOR_SEARCH_MAX_BYTES', 1)
                compare('?limit=1', projected=False)

            private = {**credentials, 'Accept': media_type}
            origin = {**private, 'Host': 'codeyun.test', 'X-Forwarded-Proto': 'https'}
            compare('?limit=1', request_headers=origin)
            snapshot = http(upstream, 'GET', path + '?limit=1', headers=private)
            assert snapshot[1].get_content_type() == media_type and 'records' in json.loads(snapshot[2])
            supports_snapshot = False
            compare('?limit=1', projected=False)
            supports_snapshot = True

            with Session(engine) as session:
                save_feature_access_policy_overrides(session, subject_type='user', subject_user_id=reader_id,
                                                     overrides={'paper-research': 'allow', 'paper-research.papers': 'deny'})
                session.commit()
            compare('?limit=1', status=403, projected=False)
        finally:
            candidate.stop_worker(worker)
            engine.dispose()


def test_account_usage_node_aggregates_authenticated_owner_measurements(monkeypatch, tmp_path):
    monkeypatch.setattr(auth, 'SECRET_KEY', secrets.token_hex(32))
    monkeypatch.setattr(library_storage, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path / 'data'))
    monkeypatch.setattr(account_usage_core, 'time', SimpleNamespace(time=lambda: 1795470000.125))
    engine = create_engine(f'sqlite:///{(tmp_path / "usage.sqlite").as_posix()}')
    for table in (User, NoteNode, NoteEdge, SheetDocument, WorkbookDocument, SheetPageSnapshot,
                  GraphResource, ResourceAccessGrant, PdfDocument, LibraryBookAsset):
        table.__table__.create(engine)
    with Session(engine) as session:
        owner = User(username='usage-owner', hashed_password='unused', is_active=True)
        viewer = User(username='usage-viewer', hashed_password='unused', is_active=True)
        session.add_all([owner, viewer])
        session.flush()
        owner_id, viewer_id = owner.id, viewer.id
        owner_headers = {'Authorization': f'Bearer {auth.create_user_access_token(owner)}'}
        viewer_headers = {'Authorization': f'Bearer {auth.create_user_access_token(viewer)}'}
        session.add_all([
            NoteNode(id='usage-note', user_id=owner_id, content='正文', deleted_at=1),
            SheetDocument(id='usage-sheet', owner_user_id=owner_id, document_json={'data': [['中文']]}),
            GraphResource(id=409, owner_id=owner_id, kind='document', title='个人图谱', content=b'owned', deleted=True),
            ResourceAccessGrant(resource_type='project_graph', resource_id='409', subject_key=f'user:{viewer_id}',
                                subject_type='user', subject_user_id=viewer_id, role='viewer'),
            PdfDocument(owner_user_id=owner_id, title='Known external', source_device_id='remote',
                        source_absolute_path='/other', size_bytes=2400),
            PdfDocument(owner_user_id=owner_id, title='Unknown external', source_device_id='remote',
                        source_absolute_path='/unknown'),
        ])
        session.commit()

    root = library_storage.library_owner_roots(owner_id)[0]
    root.mkdir(parents=True)
    hosted = root / 'fixture.pdf'
    hosted.write_bytes(b'f' * 73)
    other = library_storage.library_owner_roots(viewer_id)[0]
    other.mkdir(parents=True)
    (other / 'private.pdf').write_bytes(b'v' * 11)

    def sessions():
        with Session(engine) as session:
            yield session

    app = FastAPI()
    app.include_router(account_usage_api.router, prefix='/api/resources')
    app.dependency_overrides[auth.get_session] = sessions
    path = ACCOUNT_USAGE_URL
    media_type = account_usage_api.ACCOUNT_USAGE_MEDIA_TYPE
    native = 'X-CodeYun-Account-Usage'
    supports_snapshot = True

    @app.middleware('http')
    async def previous_backend(request, call_next):
        if not supports_snapshot and request.headers.get('accept') == media_type:
            request.scope['headers'] = [(key, value) for key, value in request.scope['headers'] if key != b'accept']
            request = Request(request.scope, request.receive)
        return await call_next(request)

    revision, _ = release_content(candidate.ROOT)
    node = candidate.node_script_command(candidate.ROOT / candidate.SERVER_FILE)[0]
    with serve(app) as upstream:
        release = candidate.SlotRelease(revision, node, {}, python_port=upstream, default_api=True)
        with socket.socket() as address:
            address.bind(('127.0.0.1', 0))
            port = address.getsockname()[1]
        worker = candidate.start_worker(release, candidate.ROOT, port)
        try:
            def compare(headers, suffix='', *, status=200, projected=True):
                expected = http(upstream, 'GET', path + suffix, headers=headers)
                actual = http(port, 'GET', path + suffix, headers=headers)
                assert actual[0] == expected[0] == status
                assert actual[1].get('WWW-Authenticate') == expected[1].get('WWW-Authenticate')
                assert actual[1].get(native) == ('typescript' if projected else None)
                assert json.loads(actual[2]) == json.loads(expected[2])
                if projected:
                    assert actual[1].get_all('Cache-Control') == ['private, no-store']
                return json.loads(actual[2])

            compare({}, status=401, projected=False)
            compare({'Authorization': 'Bearer invalid'}, status=401, projected=False)
            report = compare(owner_headers, f'?owner_id={viewer_id}')
            assert report['owner_id'] == owner_id
            by_key = {category['key']: category for category in report['categories']}
            assert by_key['notes']['retained_bytes'] == by_key['notes']['data_bytes'] > 0
            assert by_key['project_graph']['total_bytes'] == by_key['project_graph']['retained_bytes'] > 0
            library = by_key['library']
            assert library['file_bytes'] == 73
            assert library['external_reference_bytes'] == 2400 and library['unknown_external_size_count'] == 1
            assert library['total_bytes'] == library['data_bytes'] + 73
            assert compare(viewer_headers, f'?owner_id={owner_id}')['total_bytes'] == 11
            hosted.write_bytes(b'f' * 82)
            assert compare(owner_headers)['total_bytes'] == report['total_bytes'] + 9

            protocol_headers = {**owner_headers, 'Accept': media_type}
            snapshot = http(upstream, 'GET', path, headers=protocol_headers)
            assert snapshot[1].get_content_type() == media_type and 'total_bytes' not in json.loads(snapshot[2])
            compare({**protocol_headers, 'Host': 'codeyun.test', 'X-Forwarded-Proto': 'https'})
            supports_snapshot = False
            compare(owner_headers, projected=False)
            supports_snapshot = True

            real_measure = account_usage_api.measure_account_usage
            def near_limit(session, user_id):
                measurement = real_measure(session, user_id)
                measurement.categories[2].file_bytes = 2**53 - 1
                return measurement
            with monkeypatch.context() as legacy:
                legacy.setattr(account_usage_api, 'measure_account_usage', near_limit)
                assert compare(owner_headers, projected=False)['total_bytes'] > 2**53

            with Session(engine) as session:
                session.get(User, owner_id).is_active = False
                session.commit()
            compare(owner_headers, status=400, projected=False)
        finally:
            candidate.stop_worker(worker)
            engine.dispose()


def test_note_palette_node_matches_python_aliases_and_account_scope(monkeypatch, tmp_path):
    monkeypatch.setattr(auth, 'SECRET_KEY', secrets.token_hex(32))
    engine = create_engine(f'sqlite:///{(tmp_path / "palette.sqlite").as_posix()}')
    for table in (User.__table__, AppSetting.__table__, NoteNode.__table__):
        table.create(engine)
    with Session(engine) as session:
        member = User(username='palette-member', hashed_password='unused', is_active=True)
        guest = User(username=notes_guest.GUEST_NOTES_USERNAME, nickname=notes_guest.GUEST_NOTES_NICKNAME,
                     password_plain='not-login', hashed_password='unused', is_active=True)
        session.add_all([member, guest])
        session.flush()
        member_id = member.id
        headers = {'Authorization': f'Bearer {auth.create_user_access_token(member)}'}
        key = build_note_category_palette_setting_key(member_id)
        session.add_all([
            AppSetting(key=key, value={'items': [
                {'key': 'astral', 'label': '🍀', 'order': 30, 'color': '#234567'},
                {'key': 'bmp', 'label': '\ue000', 'order': 30, 'color': '#345678'},
                {'key': 'first', 'label': 'Alpha', 'order': 40, 'color': '#456789'},
                {'key': 'second', 'label': 'alpha', 'order': 40, 'color': '#567890'},
                {'key': 'anchor:member-anchor', 'label': '旧名', 'order': 50, 'color': '#345679'},
                {'key': 'import_internal', 'label': '导入脚本分类', 'color': '#678901'},
            ]}),
            AppSetting(key=build_note_type_palette_setting_key(guest.id),
                       value={'items': [{'key': 'guest', 'label': '游客分类', 'color': '#789012'}]}),
            AppSetting(key=notes_guest.GUEST_NOTES_SEED_SETTING_KEY, value={'version': notes_guest.GUEST_NOTES_SEED_VERSION}),
            NoteNode(id='member-note', numeric_id=101, user_id=member_id, title='成员样例', content='', color='#e82929',
                     note_categories=[{'key': 'astral', 'weight': 33}, {'key': 'used', 'weight': 67}]),
            NoteNode(id='member-anchor', numeric_id=103, user_id=member_id, title='锚点样例', content='',
                     weight=2, start_at=12345.5),
            NoteNode(id='guest-note', numeric_id=102, user_id=guest.id, title='游客样例', content='',
                     note_categories=[{'key': 'guest', 'weight': 100}]),
        ])
        session.commit()

    def sessions():
        with Session(engine) as session:
            yield session

    app = FastAPI()
    for path in NOTE_CATEGORY_PALETTE_URLS:
        app.add_api_route(path, notes_api.get_note_category_palette, response_model=notes_api.NoteCategoryPaletteResponse)
    app.dependency_overrides[auth.get_session] = sessions
    native = 'X-CodeYun-Note-Category-Palette'
    revision, _ = release_content(candidate.ROOT)
    node = candidate.node_script_command(candidate.ROOT / candidate.SERVER_FILE)[0]
    with serve(app) as upstream:
        release = candidate.SlotRelease(revision, node, {}, python_port=upstream, default_api=True)
        with socket.socket() as address:
            address.bind(('127.0.0.1', 0))
            port = address.getsockname()[1]
        worker = candidate.start_worker(release, candidate.ROOT, port)
        try:
            for path in NOTE_CATEGORY_PALETTE_URLS:
                original = http(upstream, 'GET', path, headers=headers)
                projected = http(port, 'GET', path, headers=headers)
                assert projected[0] == original[0] == 200 and projected[1][native] == 'typescript'
                assert projected[1].get_all('Content-Type') == ['application/json']
                items = json.loads(projected[2])['items']
                assert items == json.loads(original[2])['items']
                keys = [item['key'] for item in items]
                assert keys.index('bmp') < keys.index('astral') and keys.index('first') < keys.index('second')
                assert 'import_internal' not in keys and 'guest' not in keys
                assert next(item for item in items if item['key'] == 'astral')['usage_count'] == 0.33
                assert next(item for item in items if item['key'] == 'used')['usage_count'] == 0.67
                anchor = next(item for item in items if item['key'] == 'anchor:member-anchor')
                assert (anchor['label'], anchor['anchor_start_at']) == ('锚点样例', 12345.5)
                assert any(item['source'] == 'legacy' and item['color'] == '#E82929' for item in items)

                visitor = http(port, 'GET', path)
                assert visitor[0] == 200 and visitor[1][native] == 'typescript'
                assert [item['key'] for item in json.loads(visitor[2])['items']] == ['uncategorized', 'guest']
                rejected = http(port, 'GET', path, headers={'Authorization': 'Bearer invalid'})
                assert rejected[0] == 401 and native not in rejected[1]

            with Session(engine) as session:
                session.get(AppSetting, key).value = {
                    'items': [{'key': 'large-order', 'label': '旧排序', 'order': 2**55 + 1, 'color': '#234567'}],
                }
                session.commit()
            path = NOTE_CATEGORY_PALETTE_URLS[0]
            fallback = http(port, 'GET', path, headers=headers)
            assert fallback[0] == 200 and native not in fallback[1]
            assert fallback[2] == http(upstream, 'GET', path, headers=headers)[2]
            assert next(item for item in json.loads(fallback[2])['items'] if item['key'] == 'large-order')['order'] == 2**55 + 1
        finally:
            candidate.stop_worker(worker)


def test_codex_weekly_quota_reads_atomic_history_after_live_auth(monkeypatch, tmp_path):
    monkeypatch.setattr(auth, 'SECRET_KEY', secrets.token_hex(32))
    engine = create_engine(f'sqlite:///{(tmp_path / "quota.sqlite").as_posix()}')
    User.__table__.create(engine)
    with Session(engine) as session:
        user = User(username='quota-member', hashed_password='unused', is_active=True)
        session.add(user)
        session.flush()
        user_id = user.id
        credentials = {'Authorization': f'Bearer {auth.create_user_access_token(user)}'}
        session.commit()

    def sessions():
        with Session(engine) as session:
            yield session

    path = CODEX_WEEKLY_QUOTA_URL
    history = tmp_path / 'weekly_quota_history.json'
    reads = []

    def read_python():
        reads.append(True)
        return weekly_quota.list_codex_weekly_quota_snapshots(history)

    monkeypatch.setattr(notes_api, 'list_codex_weekly_quota_snapshots', read_python)
    app = FastAPI()
    app.add_api_route(path, notes_api.get_codex_weekly_quota_snapshots)
    app.dependency_overrides[auth.get_session] = sessions
    private_type = notes_api.CODEX_WEEKLY_QUOTA_ACCESS_TYPE
    native = 'X-CodeYun-Codex-Weekly-Quota'
    supports_access_probe = True

    @app.middleware('http')
    async def earlier_python(request, call_next):
        if not supports_access_probe and request.headers.get('accept') == private_type:
            request.scope['headers'] = [(key, value) for key, value in request.scope['headers'] if key != b'accept']
            request = Request(request.scope, request.receive)
        return await call_next(request)

    revision, _ = release_content(candidate.ROOT)
    node = candidate.node_script_command(candidate.ROOT / candidate.SERVER_FILE)[0]
    with serve(app) as upstream:
        release = candidate.SlotRelease(revision, node, {}, python_port=upstream, default_api=True,
                                        codex_weekly_quota_history=str(history))
        with socket.socket() as address:
            address.bind(('127.0.0.1', 0))
            port = address.getsockname()[1]
        worker = candidate.start_worker(release, candidate.ROOT, port)
        try:
            for headers in ({}, {'Authorization': 'Bearer invalid'}):
                denied = http(port, 'GET', path, headers=headers)
                original = http(upstream, 'GET', path, headers=headers)
                assert denied[0] == original[0] == 401 and denied[2] == original[2]
                assert denied[1]['WWW-Authenticate'] == original[1]['WWW-Authenticate']
                assert native not in denied[1]
            empty = http(port, 'GET', path, headers=credentials)
            assert empty[0] == 200 and empty[1][native] == 'typescript'
            assert json.loads(empty[2]) == {'snapshots': []} and not reads

            days = [{'date': '2026-11-16', 'remaining_percent': 52, 'observed_at': '2026-11-16T03:00:00'},
                    {'date': '2026-11-15', 'remaining_percent': 80, 'observed_at': '2026-11-15T15:00:00'},
                    {'date': '2026-11-16', 'remaining_percent': 42, 'observed_at': '2026-11-16T10:00:00'}]
            history.write_text(json.dumps({'version': 2, 'snapshots': [*days, {}, 'old junk']}), encoding='utf-8')
            reply = http(port, 'GET', path, headers={**credentials, 'Accept': private_type})
            assert reply[0] == 200 and reply[1][native] == 'typescript' and not reads
            assert json.loads(reply[2]) == {'snapshots': [days[1], days[0], days[2]]}
            assert reply[1].get_all('Cache-Control') == ['private, no-store']
            assert reply[1].get_all('Content-Type') == ['application/json']
            forwarded = {**credentials, 'Accept': private_type, 'Host': 'examples.test', 'X-Forwarded-Proto': 'https'}
            assert http(upstream, 'GET', path, headers=forwarded)[0] == 200
            assert http(upstream, 'GET', path, headers={**credentials, 'Accept': private_type})[0] == 204

            latest = weekly_quota.record_codex_weekly_quota_snapshot(
                remaining_percent=17, observed_at=datetime(2026, 11, 17, 1), path=history)
            updated = http(port, 'GET', path, headers=credentials)
            assert updated[1][native] == 'typescript' and json.loads(updated[2])['snapshots'][-1] == latest
            supports_access_probe = False
            fallback = http(port, 'GET', path, headers=credentials)
            assert fallback[0] == 200 and native not in fallback[1] and json.loads(fallback[2]) == json.loads(updated[2])
            supports_access_probe = True

            for payload in ({'version': 1, 'snapshots': [{'date': '2026-11-15', 'remaining_percent': 14}]},
                            {'version': 2, 'snapshots': [{'date': '2026-11-17', 'legacy': 2**55 + 1}]}):
                history.write_text(json.dumps(payload), encoding='utf-8')
                fallback = http(port, 'GET', path, headers=credentials)
                assert fallback[0] == 200 and native not in fallback[1]
                assert json.loads(fallback[2]) == {'snapshots': weekly_quota.list_codex_weekly_quota_snapshots(history)}
            with Session(engine) as session:
                session.get(User, user_id).is_active = False
                session.commit()
            stale = http(port, 'GET', path, headers=credentials)
            assert stale[0] == 400 and native not in stale[1]
        finally:
            candidate.stop_worker(worker)


def test_common_site_logo_cache_streams_from_node_after_python_account_validation(monkeypatch, tmp_path):
    monkeypatch.setattr(auth, 'SECRET_KEY', secrets.token_hex(32))
    monkeypatch.setattr(sites_api, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    origins = []

    def download(origin):
        origins.append(origin)
        return (b'fixture-logo' if len(origins) == 1 else b'updated-fixture'), 'image/png'

    monkeypatch.setattr(sites_api, '_download_logo', download)
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    User.__table__.create(engine)
    with Session(engine) as session:
        member = User(username='logo-fixture', hashed_password='unused', is_active=True)
        session.add(member)
        session.commit()
        member_id = member.id
        credentials = {'Authorization': f'Bearer {auth.create_user_access_token(member)}'}

    def sessions():
        with Session(engine) as session:
            yield session

    app = FastAPI()
    app.include_router(sites_api.router, prefix='/api/common-sites')
    app.dependency_overrides[auth.get_session] = sessions
    legacy = False

    @app.middleware('http')
    async def simulate_old_worker(request, call_next):
        if legacy and request.url.path == '/api/common-sites/_logo-cache':
            return Response(status_code=404)
        return await call_next(request)

    raw_query = '?site_url=HTTPS%3A%2F%2FExample.com%3A443%2Fsome%2Fpage'
    public = '/api/common-sites/logo' + raw_query
    refresh = '/api/common-sites/logo/refresh' + raw_query
    metadata = '/api/common-sites/_logo-cache' + raw_query
    native = 'X-CodeYun-Common-Site-Logo'
    revision, _ = release_content(candidate.ROOT)
    node = candidate.node_script_command(candidate.ROOT / candidate.SERVER_FILE)[0]
    with serve(app) as upstream:
        release = candidate.SlotRelease(revision, node, {}, python_port=upstream, default_api=True,
                                        common_site_logo_cache=str(sites_api.logo_cache_directory()))
        with socket.socket() as address:
            address.bind(('127.0.0.1', 0))
            port = address.getsockname()[1]
        worker = candidate.start_worker(release, candidate.ROOT, port)
        try:
            for path in (public, COMMON_SITE_LOGO_PROBE):
                original = http(upstream, 'GET', path)
                proxied = http(port, 'GET', path)
                assert proxied[0] == original[0] == 401
                assert proxied[2] == original[2]
                assert proxied[1]['WWW-Authenticate'] == original[1]['WWW-Authenticate']
                assert native not in proxied[1]
            assert not origins

            first = http(port, 'GET', public, headers=credentials)
            assert first[0] == 200 and first[2] == b'fixture-logo' and native not in first[1]
            assert origins == ['https://example.com']
            for headers in (credentials, {**credentials, 'Range': 'bytes=0-2'}):
                original = http(upstream, 'GET', public, headers=headers)
                proxied = http(port, 'GET', public, headers=headers)
                assert proxied[0] == original[0] and proxied[2] == original[2]
                for key in ('Content-Type', 'Content-Length', 'Cache-Control', 'Last-Modified', 'ETag', 'Content-Range'):
                    assert proxied[1].get(key) == original[1].get(key)
                assert proxied[1][native] == 'typescript'
            assert http(port, 'GET', public, headers={**credentials, 'Range': 'bytes=-3'})[1].get(native) is None

            private_headers = {**credentials, 'Accept': sites_api.LOGO_CACHE_MEDIA_TYPE}
            assert http(port, 'GET', metadata, headers=private_headers)[0] == 404
            assert http(upstream, 'GET', metadata, headers={**private_headers, 'Host': 'example.test'})[0] == 404
            assert http(port, 'GET', '/api/common-sites/logo?site_url=invalid', headers=credentials)[0] == 422

            legacy = True
            previous = http(port, 'GET', public, headers=credentials)
            assert previous[2] == b'fixture-logo' and native not in previous[1] and len(origins) == 1
            legacy = False
            refilled = http(port, 'POST', refresh, headers=credentials)
            assert refilled[0] == 200 and refilled[2] == b'updated-fixture' and native not in refilled[1]
            current = http(port, 'GET', public, headers=credentials)
            assert current[2] == b'updated-fixture' and current[1][native] == 'typescript'
            assert current[1]['etag'] != first[1]['etag'] and len(origins) == 2

            with Session(engine) as session:
                member = session.get(User, member_id)
                member.is_active = False
                session.add(member)
                session.commit()
            denied = http(port, 'GET', public, headers=credentials)
            original = http(upstream, 'GET', public, headers=credentials)
            assert denied[0] == original[0] == 400
            assert denied[2] == original[2] and native not in denied[1]
        finally:
            candidate.stop_worker(worker)


def test_admin_download_catalog_is_native_but_checks_current_python_permissions(monkeypatch, tmp_path):
    monkeypatch.setattr(auth, 'SECRET_KEY', secrets.token_hex(32))
    monkeypatch.setattr(bundles, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    package = tmp_path / '工具.zip'
    package.write_bytes(b'0123456789')
    bundles.publish_download_bundle('app', title='工具', files=[package], category='software')
    bundles.publish_download_bundle('migration', title='迁移文件', files=[package])
    staging = bundles.download_root() / '.staging-fixture'
    staging.mkdir()
    (staging / 'manifest.json').write_text('{"id":"staged","category":"software"}', encoding='utf-8')
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    User.__table__.create(engine)
    with Session(engine) as session:
        admin = User(username='admin-fixture', hashed_password='unused', is_active=True, is_superuser=True)
        member = User(username='member-fixture', hashed_password='unused', is_active=True)
        session.add_all([admin, member])
        session.commit()
        admin_id = admin.id
        admin_header = {'Authorization': f'Bearer {auth.create_user_access_token(admin)}'}
        member_header = {'Authorization': f'Bearer {auth.create_user_access_token(member)}'}

    def sessions():
        with Session(engine) as session:
            yield session

    app = FastAPI()
    app.include_router(downloads_api.router, prefix='/api/admin-downloads')
    app.dependency_overrides[downloads_api.get_session] = sessions
    requests = []
    legacy_upstream = False

    @app.middleware('http')
    async def observe(request, call_next):
        requests.append((request.url.path, request.headers.get('accept')))
        if legacy_upstream:
            request.scope['headers'] = [(key, val) for key, val in request.scope['headers'] if key != b'accept']
        return await call_next(Request(request.scope, request.receive))

    revision, _ = release_content(candidate.ROOT)
    node = candidate.node_script_command(candidate.ROOT / candidate.SERVER_FILE)[0]
    with serve(app) as upstream:
        release = candidate.SlotRelease(revision, node, {}, python_port=upstream, default_api=True,
                                        admin_download_root=str(bundles.download_root()))
        with socket.socket() as address:
            address.bind(('127.0.0.1', 0))
            port = address.getsockname()[1]
        worker = candidate.start_worker(release, candidate.ROOT, port)
        try:
            candidate.verify_http(port, revision, admin_download_baselines(upstream))
            catalog = ADMIN_DOWNLOAD_CATALOG_URL
            metadata = '/api/admin-downloads/app/metadata'
            missing = ADMIN_DOWNLOAD_METADATA_URL

            def compare(path, headers, status, native=True):
                original = http(upstream, 'GET', path, headers=headers)
                requests.clear()
                actual = http(port, 'GET', path, headers=headers)
                assert actual[0] == original[0] == status
                assert json.loads(actual[2]) == json.loads(original[2])
                for name in ('WWW-Authenticate', 'Cache-Control', 'Referrer-Policy', 'X-Content-Type-Options'):
                    assert actual[1].get(name) == original[1].get(name)
                assert actual[1].get(ADMIN_DOWNLOAD_HEADER) == ('typescript' if native else None)
                assert requests[0] == (catalog, downloads_api.CATALOG_ACCESS_MEDIA_TYPE)
                if native:
                    assert len(requests) == 1
                return json.loads(actual[2])

            assert [item['id'] for item in compare(catalog, admin_header, 200)['items']] == ['app']
            compare(metadata, {}, 401)
            compare(catalog, member_header, 403)
            compare(missing, admin_header, 404)
            status, headers, _ = http(port, 'POST', '/api/admin-downloads/session', headers=admin_header)
            assert status == 200
            cookie = {'Cookie': headers['Set-Cookie'].split(';', 1)[0]}
            compare(metadata, cookie, 200)
            compare(metadata, {**cookie, **member_header}, 403)
            status, headers, body = http(port, 'GET', '/api/admin-downloads/app/files/%E5%B7%A5%E5%85%B7.zip',
                                         headers={**cookie, 'Range': 'bytes=3-6'})
            assert status == 206 and headers['Content-Range'] == 'bytes 3-6/10' and body == b'3456'
            assert headers.get(ADMIN_DOWNLOAD_HEADER) is None

            bundles.publish_download_bundle('updated', title='新增工具', files=[package], category='software')
            assert [item['id'] for item in compare(catalog, cookie, 200)['items']] == ['updated', 'app']
            manifest = bundles.download_root() / 'updated' / 'manifest.json'
            wide_payload = json.loads(manifest.read_text(encoding='utf-8'))
            wide_payload['files'][0]['bytes'] = 2**53 + 1
            manifest.write_text(json.dumps(wide_payload), encoding='utf-8')
            legacy_metadata = compare('/api/admin-downloads/updated/metadata', cookie, 200, native=False)
            assert legacy_metadata['files'][0]['bytes'] == 2**53 + 1
            legacy_upstream = True
            compare(metadata, cookie, 200, native=False)
            legacy_upstream = False
            with Session(engine) as session:
                owner = session.get(User, admin_id)
                owner.is_superuser = False
                session.add(owner)
                session.commit()
            compare(metadata, cookie, 403)
        finally:
            candidate.stop_worker(worker)
            engine.dispose()


def test_author_resume_reads_use_live_python_permissions_and_shared_files(monkeypatch, tmp_path):
    monkeypatch.setattr(auth, 'SECRET_KEY', secrets.token_hex(32))
    seed = tmp_path / 'seed'
    data = tmp_path / 'data'
    latex = data / 'latex'
    images = data / 'images'
    document = data / 'resume.json'
    version = latex / '2015'
    for folder in (seed, images, version):
        folder.mkdir(parents=True)
    payload = {'experiences': [{'id': 'sample', 'startDate': '2020', 'paragraphs': ['示例']}], 'thoughts': []}
    (seed / 'resume.json').write_text(json.dumps(payload), encoding='utf-8')
    (seed / 'portrait.jpg').write_bytes(b'synthetic portrait')
    (version / 'page-1.png').write_bytes(b'0123456789')
    (version / 'page-1.preview.webp').write_bytes(b'preview')
    (version / 'template.tex').write_bytes(b'first\r\nsecond\rthird\n')
    image = f'{"f" * 64}.png'
    (images / image).write_bytes(b'uploaded image fixture')
    monkeypatch.setattr(resume_api, 'RESUME_SEED_DIR', seed)
    monkeypatch.setattr(resume_api, 'resume_document_path', lambda: document)
    monkeypatch.setattr(resume_api, 'latex_archive_root', lambda: latex)
    monkeypatch.setattr(resume_api, 'resume_images_root', lambda: images)

    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    User.__table__.create(engine)
    with Session(engine) as session:
        admin = User(username='resume-admin', hashed_password='unused', is_active=True, is_superuser=True)
        member = User(username='resume-member', hashed_password='unused', is_active=True)
        session.add_all([admin, member])
        session.commit()
        admin_id = admin.id
        admin_header = {'Authorization': f'Bearer {auth.create_user_access_token(admin)}'}
        member_header = {'Authorization': f'Bearer {auth.create_user_access_token(member)}'}

    def sessions():
        with Session(engine) as session:
            yield session

    access = f'{AUTHOR_RESUME_URL}/access'
    archive = f'{AUTHOR_RESUME_URL}/latex'
    page = f'{archive}/2015/pages/1'
    app = FastAPI()
    app.include_router(resume_api.router, prefix='/api/admin')
    app.dependency_overrides[auth.get_session] = sessions
    requests = []
    legacy_upstream = False

    @app.middleware('http')
    async def observe(request, call_next):
        requests.append(request.url.path)
        if legacy_upstream and request.url.path == access:
            return Response(status_code=404)
        return await call_next(request)

    revision, _ = release_content(candidate.ROOT)
    node = candidate.node_script_command(candidate.ROOT / candidate.SERVER_FILE)[0]
    with serve(app) as upstream:
        config = {'document': str(document), 'seed': str(seed), 'latex': str(latex), 'images': str(images)}
        release = candidate.SlotRelease(revision, node, {}, python_port=upstream, default_api=True, author_resume=config)
        with socket.socket() as address:
            address.bind(('127.0.0.1', 0))
            port = address.getsockname()[1]
        worker = candidate.start_worker(release, candidate.ROOT, port)
        try:
            candidate.verify_http(port, revision, author_resume_baselines(upstream))

            def compare(path, headers, status, *, native=True):
                original_status, original_headers, original_body = http(upstream, 'GET', path, headers=headers)
                requests.clear()
                actual_status, actual_headers, body = http(port, 'GET', path, headers=headers)
                assert actual_status == original_status == status
                for name in ('WWW-Authenticate', 'Cache-Control', 'Vary', 'X-Content-Type-Options', 'Content-Type',
                             'Content-Range', 'Content-Disposition', 'Last-Modified', 'ETag', 'Accept-Ranges'):
                    assert actual_headers.get(name) == original_headers.get(name)
                assert actual_headers.get(AUTHOR_RESUME_HEADER) == ('typescript' if native else None)
                assert requests == ([access] if native else [access, path.split('?', 1)[0]])
                if original_headers.get_content_type() == 'application/json':
                    assert json.loads(body) == json.loads(original_body)
                    return json.loads(body)
                assert body == original_body
                return body

            assert http(upstream, 'GET', access, headers=admin_header)[0] == 204
            assert compare(AUTHOR_RESUME_URL, admin_header, 200)['experiences'][0]['endDate'] == '2020'
            assert compare(archive, admin_header, 200)[0]['pages'] == [1]
            assert compare(page, admin_header, 200) == b'0123456789'
            assert compare(f'{page}?size=preview', admin_header, 200) == b'preview'
            assert compare(f'{archive}/2015/source', admin_header, 200) == b'first\nsecond\nthird\n'
            compare(f'{AUTHOR_RESUME_URL}/images/{image}', admin_header, 200)
            compare(f'{archive}/2015/pages/2', admin_header, 404)
            compare(page, member_header, 400)
            compare(page, {'Authorization': 'Bearer invalid'}, 401)
            compare(page, {**admin_header, 'Range': 'bytes=3-6'}, 206)
            compare(page, {**admin_header, 'Range': 'bytes=-3'}, 206, native=False)
            compare(f'{page}?size=invalid', admin_header, 422, native=False)

            edit = {'startDate': '2021', 'endDate': '2022', 'body': '第一段\n\n第二段'}
            status, headers, _ = http(port, 'PATCH', f'{AUTHOR_RESUME_URL}/entries/experience/sample',
                                      body=json.dumps(edit), headers={**admin_header, 'Content-Type': 'application/json'})
            assert status == 200 and headers.get(AUTHOR_RESUME_HEADER) is None
            latest = compare(AUTHOR_RESUME_URL, admin_header, 200)
            assert latest['experiences'][0]['paragraphs'] == ['第一段', '第二段']
            legacy_upstream = True
            compare(AUTHOR_RESUME_URL, admin_header, 200, native=False)
            legacy_upstream = False

            with Session(engine) as session:
                owner = session.get(User, admin_id)
                owner.is_superuser = False
                session.commit()
            compare(AUTHOR_RESUME_URL, admin_header, 400)
        finally:
            candidate.stop_worker(worker)
            engine.dispose()


def test_freebill_gateway_preserves_authorized_dataset_views(monkeypatch, tmp_path):
    monkeypatch.setattr(auth, 'SECRET_KEY', secrets.token_hex(32))
    monkeypatch.setattr(dataset, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setenv('CODEYUN_FREEBILL_WORK_DIR', str(tmp_path / 'personal'))
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    for table in (AppSetting, FeatureAccessPolicy, User):
        table.__table__.create(engine)

    def session_dependency():
        with Session(engine) as session:
            yield session

    def allow(user_id, enabled):
        with Session(engine) as session:
            save_feature_access_policy_overrides(session, subject_type='user', subject_user_id=user_id,
                                                 overrides={'note-tools': 'allow',
                                                            'notes.freebill': 'allow' if enabled else 'deny'})

    users = []
    with Session(engine) as session:
        for number in (1, 2):
            user = User(username=f'freebill-gateway-{number}', hashed_password='unused', is_active=True)
            session.add(user)
            session.commit()
            users.append((user.id, {'Authorization': f'Bearer {auth.create_user_access_token(user)}'}))
    for user_id, _ in users:
        allow(user_id, True)

    app = FastAPI()
    app.include_router(freebill_router, prefix='/api/freebill')
    app.dependency_overrides[access_api.get_session] = session_dependency
    accepts = []
    legacy_upstream = False

    @app.middleware('http')
    async def observe_negotiation(request, call_next):
        accepts.append(request.headers.get('accept'))
        if legacy_upstream:
            request.scope['headers'] = [(name, value) for name, value in request.scope['headers'] if name != b'accept']
        return await call_next(Request(request.scope, request.receive))

    revision, _ = release_content(candidate.ROOT)
    node = candidate.node_script_command(candidate.ROOT / candidate.SERVER_FILE)[0]
    with serve(app) as upstream, socket.socket() as address:
        address.bind(('127.0.0.1', 0))
        port = address.getsockname()[1]
        address.close()
        release = candidate.SlotRelease(revision, node, {}, python_port=upstream, default_api=True)
        process = candidate.start_worker(release, candidate.ROOT, port)
        try:
            route = FREEBILL_RULES_URL + '?dataset=demo'
            first, second = (headers for _, headers in users)
            for path, auth_headers, expected in (
                (route, {}, {401, 403}),
                (route, {'Authorization': 'Bearer incorrect'}, {401}),
                (route, first, {200}),
                (FREEBILL_RULES_URL + '?dataset=invalid', first, {422}),
                (FREEBILL_RULES_URL + '?dataset=personal&dataset=demo', second, {200}),
            ):
                baseline = http(upstream, 'GET', path, headers=auth_headers)
                request_count = len(accepts)
                status, headers, body = http(port, 'GET', path, headers=auth_headers)
                assert accepts[request_count:] == [INTERPRET_RULE_STATE_MEDIA_TYPE]
                assert status == baseline[0] and status in expected
                assert json.loads(body) == json.loads(baseline[2])
                assert headers.get(FREEBILL_RULES_HEADER) == ('typescript' if status == 200 else None)
                assert headers.get('WWW-Authenticate') == baseline[1].get('WWW-Authenticate')
                if status == 200:
                    assert headers['Cache-Control'] == 'private, no-store'

            edit = {'rules': [{'name': 'First account only', 'matcher': {'kind': 'field', 'field': 'type',
                     'op': 'eq', 'value': '餐饮'}, 'set_nature': '常规'}]}
            result = http(port, 'PUT', route, headers={**first, 'Content-Type': 'application/json'}, body=json.dumps(edit))
            assert result[0] == 200, result[2]
            assert result[1].get(FREEBILL_RULES_HEADER) is None
            assert json.loads(http(port, 'GET', route, headers=first)[2])['rules'][0]['name'] == 'First account only'
            assert len(json.loads(http(port, 'GET', route, headers=second)[2])['rules']) == 3
            assert json.loads(http(port, 'GET', FREEBILL_RULES_URL, headers=first)[2])['rules'] == []

            dashboard = f'{FREEBILL_DASHBOARD_URL}?dataset=demo'
            program = f'{FREEBILL_DASHBOARD_PROGRAM_URL}?dataset=demo'

            def compare_view(path, headers, *, body=None, status=200, projected=True, marker=FREEBILL_DASHBOARD_HEADER):
                method = 'POST' if body is not None else 'GET'
                request = {'headers': headers}
                if body is not None:
                    request = {'headers': {**headers, 'Content-Type': 'application/json'}, 'body': json.dumps(body)}
                baseline = http(upstream, method, path, **request)
                actual = http(port, method, path, **request)
                assert actual[0] == baseline[0] == status
                assert json.loads(actual[2]) == json.loads(baseline[2])
                assert actual[1].get(marker) == ('typescript' if projected else None)
                assert actual[1].get('WWW-Authenticate') == baseline[1].get('WWW-Authenticate')
                if projected:
                    assert actual[1].get_all('Cache-Control') == ['private, no-store']
                return json.loads(actual[2])

            anonymous = http(upstream, 'GET', dashboard)[0]
            assert anonymous in (401, 403)
            compare_view(dashboard, {}, status=anonymous, projected=False)
            for filters in ({}, {'trend_granularity': 'day'}, {'trend_granularity': 'year', 'trend_standard_nature': '理财'},
                            {'start_date': '2025-11-01', 'end_date': '2025-11-30'}):
                compare_view(f'{dashboard}&{urlencode(filters)}', first)
            compare_view(dashboard + '&trend_granularity=unknown', first, status=422, projected=False)
            initial = compare_view(dashboard, second)
            with dataset.freebill_dataset_scope('demo', users[0][0]):
                sample = dataset.default_demo_records()[0]
                additional = [{**sample, 'trade_no': f'fixture-{i}', 'merchant_order_no': f'order-{i}',
                               'raw_sequence': f'sample-{i}', 'counterparty': f'new-party-{i}', 'amount': i + 0.25}
                              for i in range(12)]
                freebill_core.import_bill_records(additional, filename='gateway fixtures')
            criteria = {'program': {'default': True}, 'category_dimensions': ['type', 'counterparty'],
                        'trend_granularity': 'week'}
            response = compare_view(program, first, body=criteria)
            assert response['summary']['total_count'] == initial['summary']['total_count'] + 12
            food = next(row for row in response['category_tree'] if row['name'] == '餐饮')
            tail = food['children'][-1]
            assert tail['is_remainder']
            assert tail['remainder_items'][0]['path'][0] == {'dimension': 'type', 'value': '餐饮'}
            assert 'path' not in tail
            assert compare_view(dashboard, second) == initial
            compare_view(program, first, body={**criteria, 'trend_granularity': 'unknown'}, status=422, projected=False)
            private_accept = {**first, 'Accept': freebill_api.FREEBILL_DASHBOARD_MEDIA_TYPE}
            private = http(upstream, 'GET', dashboard, headers=private_accept)
            assert private[1].get_content_type() == freebill_api.FREEBILL_DASHBOARD_MEDIA_TYPE
            facts = json.loads(private[2])
            assert 'path' not in facts['category_tree'][0] and 'monthly_trend' not in facts
            compare_view(dashboard, {**private_accept, 'Host': 'codeyun.test', 'X-Forwarded-Proto': 'https'})
            with monkeypatch.context() as oversized:
                oversized.setattr(freebill_api, 'FREEBILL_VIEW_MAX_BYTES', 1)
                compare_view(dashboard, first, projected=False)
            records = f'{FREEBILL_RECORDS_URL}?dataset=demo'
            branch = f'{FREEBILL_BRANCH_RECORDS_URL}?dataset=demo'
            filters = f'{FREEBILL_FILTERS_URL}?dataset=demo'
            record_edit = {'trade_no': 'DEMO-0001', 'overrides': {'amount': 999, 'type': '个人标记', 'standard_direction': '收入'}}
            edited = http(port, 'PUT', '/api/freebill/record-manual-overrides?dataset=demo',
                          headers={**first, 'Content-Type': 'application/json'}, body=json.dumps(record_edit))
            assert edited[0] == 200 and FREEBILL_RECORDS_HEADER not in edited[1]
            initial_records = compare_view(f'{records}&limit=80', first, marker=FREEBILL_RECORDS_HEADER)
            assert initial_records['total'] == initial['summary']['total_count'] + 12
            found = next(row for row in initial_records['items'] if row['trade_no'] == 'DEMO-0001')
            assert found['amount'] == 999 and found['raw_values']['amount'] == 28.5
            assert found['direction'] == '收入' and found['raw_direction'] == '支出'
            assert found['type'] == '个人标记' and found['raw_type'] == '餐饮'
            assert found['has_record_override'] == 1 and found['manual_overrides'] == record_edit['overrides']
            next_page = compare_view(f'{records}&limit=2&offset=1', first, marker=FREEBILL_RECORDS_HEADER)
            assert next_page['items'] == initial_records['items'][1:3]
            peer_records = compare_view(records, second, marker=FREEBILL_RECORDS_HEADER)
            found_peer = next(row for row in peer_records['items'] if row['trade_no'] == 'DEMO-0001')
            assert found_peer['amount'] == 28.5 and found_peer['manual_overrides'] == {}
            branch_query = {'program': {'default': True}, 'path': [{'dimension': 'type', 'value': '个人标记'}],
                            'sort_by': 'create_time', 'sort_order': 'asc', 'limit': 2}
            assert compare_view(branch, first, body=branch_query, marker=FREEBILL_RECORDS_HEADER)['items'] == [found]
            assert compare_view(branch, second, body=branch_query, marker=FREEBILL_RECORDS_HEADER)['items'] == []
            assert '个人标记' in compare_view(filters, first, marker=FREEBILL_FILTERS_HEADER)['categories']
            assert '个人标记' not in compare_view(filters, second, marker=FREEBILL_FILTERS_HEADER)['categories']
            compare_view(f'{records}&limit=501', first, status=422, projected=False, marker=FREEBILL_RECORDS_HEADER)
            compare_view(branch, first, body={'path': []}, status=400, projected=False, marker=FREEBILL_RECORDS_HEADER)
            with dataset.freebill_dataset_scope('demo', users[0][0]):
                freebill_core.import_bill_records([{**sample, 'trade_no': 'high-amount-fixture', 'amount': 1e18}],
                                                  filename='precision fixture')
            compare_view(dashboard, first, projected=False)
            compare_view(records, first, projected=False, marker=FREEBILL_RECORDS_HEADER)

            allow(users[0][0], False)
            assert http(port, 'GET', route, headers=first)[0] == 403
            compare_view(dashboard, first, status=403, projected=False)
            compare_view(program, first, body=criteria, status=403, projected=False)
            compare_view(records, first, status=403, projected=False, marker=FREEBILL_RECORDS_HEADER)
            compare_view(filters, first, status=403, projected=False, marker=FREEBILL_FILTERS_HEADER)
            compare_view(branch, first, body=branch_query, status=403, projected=False, marker=FREEBILL_RECORDS_HEADER)
            legacy_upstream = True
            compare_view(dashboard, second, projected=False)
            compare_view(records, second, projected=False, marker=FREEBILL_RECORDS_HEADER)
            status, headers, body = http(port, 'GET', route, headers=second)
            assert status == 200 and headers.get(FREEBILL_RULES_HEADER) is None
            assert json.loads(body) == json.loads(http(upstream, 'GET', route, headers=second)[2])
        finally:
            candidate.stop_worker(process)
            engine.dispose()


def test_paper_file_reads_preserve_python_contract(monkeypatch, tmp_path):
    root = tmp_path / 'paper-research'
    source = root / 'paper-library' / 'demo' / 'sources'
    (source / 'refs').mkdir(parents=True)
    figures = source / 'paper_html' / 'figures'
    figures.mkdir(parents=True)
    original_figure = figures / 'figure.png'
    with Image.effect_noise((1024, 768), 64) as figure:
        figure.save(original_figure)
    assert original_figure.stat().st_size > paper_files_api.DISPLAY_BYTES
    for file, data in {
        'paper.pdf': b'%PDF-1.4\npaper\n%%EOF\n',
        'paper.zh.json': b'{"pages":[]}',
        'refs/1.pdf': b'%PDF-1.4\nreference\n%%EOF\n',
    }.items():
        (source / file).write_bytes(data)
    references = source / 'paper_html' / 'refs.json'
    citations = {
        'r1': {'n': 1, 'pdf': True, 'arxiv': '1000.1001', 'url': 'https://arxiv.org/abs/1000.1001'},
        'r2': {'n': 2, 'pdf': True, 'arxiv': '1000.1002'},
        '__proto__': {'n': 3, 'pdf': False, 'arxiv': 'toString', 'paper': 'legacy-link'},
        'r4': {'n': 4, 'pdf': []},
        'r5': {'n': 5, 'pdf': 'legacy-truthy-value'},
    }
    references.write_text(json.dumps(citations), encoding='utf-8')
    (source / 'paper_metrics.json').write_text(json.dumps({'refs': {'r1': {'citations': 42}}}), encoding='utf-8')
    monkeypatch.setattr(paper_files_api, 'get_settings', lambda: SimpleNamespace(data_dir=root))
    monkeypatch.setattr(paper_files_api, 'sources',
                        lambda key: source if key == 'demo' else source.parent.parent / key / 'sources')
    monkeypatch.setattr(paper_files_api, 'key_by_arxiv', lambda: {'1000.1001': 'related-paper', '1000.1002': 'demo'})
    paper = {'id': 'demo', 'arxiv': '1000.1002', 'topic': 'Fixture topic'}
    monkeypatch.setattr(paper_files_api, 'collections', lambda: [
        {'id': 'first', 'name': 'First', 'desc': 'Collection description', 'papers': [paper]},
        {'id': 'second', 'name': 'Second', 'papers': [{**paper, 'topic': 'Repeated entry'}, {'id': 'unpublished'}]},
    ])
    app = FastAPI()
    app.include_router(paper_files_api.router, prefix='/api/paper-research')
    app.include_router(paper_faq_api.router, prefix='/api/paper-research')
    app.include_router(paper_highlights_api.router, prefix='/api/paper-research')
    app.include_router(paper_analysis_api.router, prefix='/api/paper-research')
    monkeypatch.setattr(paper_faq_api, 'sources', lambda _key: source)
    monkeypatch.setattr(paper_faq_api, 'get_settings', lambda: SimpleNamespace(data_dir=root))
    monkeypatch.setattr(paper_highlights_api, 'sources', lambda _key: source)
    monkeypatch.setattr(paper_highlights_api, 'get_settings', lambda: SimpleNamespace(data_dir=root))
    monkeypatch.setattr(paper_analysis_api, 'sources', lambda _key: source)
    monkeypatch.setattr(paper_analysis_api, 'get_settings', lambda: SimpleNamespace(data_dir=root))
    legacy = False
    media_type = paper_files_api.PAPER_FILE_MEDIA_TYPE
    monkeypatch.setattr(auth, 'SECRET_KEY', secrets.token_hex(32))
    engine = create_engine(f'sqlite:///{(tmp_path / "paper-media.sqlite").as_posix()}')
    for model in (User, AppSetting, FeatureAccessPolicy):
        model.__table__.create(engine)
    with Session(engine) as session:
        user = User(username='paper-media-fixture', hashed_password='unused', is_active=True, is_superuser=True)
        session.add(user)
        session.flush()
        user_id = user.id
        auth_headers = {'Authorization': f'Bearer {auth.create_user_access_token(user)}'}
        reader = User(username='paper-reader-fixture', hashed_password='unused', is_active=True, is_superuser=False)
        session.add(reader)
        session.flush()
        reader_headers = {'Authorization': f'Bearer {auth.create_user_access_token(reader)}'}
        save_feature_access_policy_overrides(session, subject_type='user', subject_user_id=reader.id,
                                             overrides={'paper-research': 'allow', 'paper-research.papers': 'allow'})
        session.commit()

    def sessions():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[auth.get_session] = sessions

    @app.middleware('http')
    async def simulate_previous_adapter(request, call_next):
        if legacy:
            request.scope['headers'] = [(key, value) for key, value in request.scope['headers'] if key != b'accept']
        return await call_next(Request(request.scope, request.receive))

    revision, _ = release_content(candidate.ROOT)
    node = candidate.node_script_command(candidate.ROOT / candidate.SERVER_FILE)[0]
    catalog_url = '/api/paper-research/papers'
    url = catalog_url + '/demo/'
    with serve(app) as upstream:
        release = candidate.SlotRelease(revision, node, {}, python_port=upstream, default_api=True,
                                        paper_discovery_root=str(root))
        with socket.socket() as address:
            address.bind(('127.0.0.1', 0))
            port = address.getsockname()[1]
        worker = candidate.start_worker(release, candidate.ROOT, port)
        try:
            def compare(path, expected, *, native=False, headers=auth_headers):
                status, original, payload = http(upstream, 'GET', url + path, headers=headers)
                actual, result, body = http(port, 'GET', url + path, headers=headers)
                assert actual == status == expected
                assert body == payload
                assert result.get('X-CodeYun-Paper-Media') == ('nodejs' if native else None)
                for key in ('Content-Type', 'Content-Length', 'Content-Disposition', 'ETag',
                            'Last-Modified', 'Accept-Ranges', 'Content-Range', 'WWW-Authenticate',
                            'Cache-Control'):
                    assert result.get(key) == original.get(key), key
                return result, body

            def compare_references(expected=200, *, projected=False, headers=auth_headers):
                status, original, payload = http(upstream, 'GET', url + 'refs', headers=headers)
                actual, result, body = http(port, 'GET', url + 'refs', headers=headers)
                assert actual == status == expected
                assert result.get('X-CodeYun-Paper-References') == ('typescript' if projected else None)
                for key in ('Content-Type', 'Cache-Control', 'WWW-Authenticate'):
                    assert result.get(key) == original.get(key), key
                assert json.loads(body) == json.loads(payload)
                return json.loads(body)

            def compare_items(path, marker, expected, native, headers):
                status, original, payload = http(upstream, 'GET', path, headers=headers)
                actual, result, body = http(port, 'GET', path, headers=headers)
                assert actual == status == expected
                assert result.get(marker) == ('typescript' if native else None)
                for key in ('Content-Type', 'Cache-Control', 'WWW-Authenticate'):
                    assert result.get(key) == original.get(key), key
                assert json.loads(body) == json.loads(payload)
                return json.loads(body)

            def compare_faq(expected=200, *, native=True, headers=auth_headers):
                return compare_items(url + 'faq', 'X-CodeYun-Paper-Faq', expected, native, headers)

            def compare_highlights(expected=200, *, native=True, headers=auth_headers):
                return compare_items(url + 'highlights', 'X-CodeYun-Paper-Highlights', expected, native, headers)

            def compare_analysis(expected=200, *, native=True, headers=auth_headers):
                return compare_items(url + 'analysis', 'X-CodeYun-Paper-Analysis', expected, native, headers)

            def compare_article(expected=200, *, native=True, headers=auth_headers):
                return compare_items(url + 'html', 'X-CodeYun-Paper-Article', expected, native, headers)

            def compare_catalog(suffix='', expected=200, *, native=True, headers=reader_headers):
                return compare_items(catalog_url + suffix, 'X-CodeYun-Paper-Catalog', expected, native, headers)

            compare_catalog(expected=403, native=False, headers={})
            compare_catalog('/demo', 403, native=False, headers={})
            compare_catalog('/unknown', 404, native=False)
            assert compare_catalog('/demo') == {
                **paper, 'collection': {'id': 'first', 'name': 'First'},
                'has_pdf': True, 'has_html': False, 'meta': None, 'title_zh': '',
            }

            compare_article(404, native=False)
            article_file = source / 'paper_html' / 'doc.json'
            article = {
                'blocks': [
                    {'id': 'title', 't': 'title', 'zh': '\x85<h1>论文标题</h1>\x1f'},
                    {'id': 'p1', 't': 'p', 'en': '<p>Original [1]</p>', 'zh': '<p>译文 [1]</p>'},
                ],
                'affiliations': ['University A', 'University A', 'author@example.org'],
                'affiliations_original': ['original attribution'],
                'author_groups': ['Published Team'],
                'custom': {'keep': True},
            }
            article_file.write_text(json.dumps(article), encoding='utf-8')
            assert compare_article()['affiliations'] == ['University A', 'University A']
            (source / 'paper_html' / 'arxiv.html').write_text(
                '<div class="ltx_authors"><span class="ltx_personname">Recovered Team</span>'
                '<span class="ltx_affiliation">University A</span>'
                '<span class="ltx_affiliation">Institute B</span></div>', encoding='utf-8',
            )
            article_result = compare_article(headers=reader_headers)
            assert article_result['blocks'] == article['blocks'] and article_result['custom'] == article['custom']
            assert article_result['affiliations'] == ['University A', 'Institute B']
            assert article_result['affiliations_original'] == ['original attribution', 'University A', 'Institute B']
            assert article_result['author_groups'] == ['Published Team', 'Recovered Team']
            paper_meta = source / 'paper.meta.json'
            meta = {'title': 'Fixture paper', 'authors': [], 'custom': {'edition': 3}}
            paper_meta.write_text(json.dumps(meta), encoding='utf-8')
            detail = compare_catalog('/demo')
            assert detail['has_html'] and detail['title_zh'] == '论文标题'
            assert detail['meta']['custom'] == {'edition': 3} and 'people' in detail['meta']
            groups = compare_catalog()['collections']
            assert [group['id'] for group in groups] == ['first', 'second']
            assert groups[0]['desc'] == 'Collection description'
            assert groups[1]['papers'][0]['topic'] == 'Repeated entry'
            assert groups[1]['papers'][1] == {
                'id': 'unpublished', 'has_pdf': False, 'has_html': False, 'meta': None, 'title_zh': '',
            }
            internal = {**reader_headers, 'Accept': paper_files_api.PAPER_CATALOG_MEDIA_TYPE, 'X-Forwarded-Proto': 'https'}
            assert compare_catalog('/demo', headers=internal) == detail
            paper_meta.write_text(json.dumps({**meta, 'legacy_number': 2**53 + 1}), encoding='utf-8')
            assert compare_catalog('/demo', native=False)['meta']['legacy_number'] == 2**53 + 1
            assert compare_catalog(native=False)['collections'][0]['papers'][0]['meta']['legacy_number'] == 2**53 + 1
            paper_meta.write_text(json.dumps(meta), encoding='utf-8')
            with monkeypatch.context() as smaller_budget:
                smaller_budget.setattr(paper_files_api, 'PAPER_CATALOG_MAX_BYTES', 64)
                assert compare_catalog('/demo', native=False) == detail
                assert compare_catalog(native=False)['collections'] == groups
            article_file.write_text(json.dumps({**article, 'legacy_number': 2**53 + 1}), encoding='utf-8')
            assert compare_article(native=False)['legacy_number'] == 2**53 + 1
            article_file.write_text(json.dumps(article), encoding='utf-8')
            compare_article(403, native=False, headers={})

            empty = compare_analysis()
            assert not empty['available'] and len(empty['questions']) == 10
            public_analysis = source / 'paper_analysis.json'
            public_snapshot = {
                'analyzed_at': '2026-11-27T12:00:00+00:00',
                'basis': [' 论文正文 ', '\x85'],
                'used_highlights': 2,
                'questions': {
                    question['id']: {'answer': '\x85现有回答\x1f', 'evidence': ' 证据 '}
                    for question in paper_analysis_api.QUESTIONS
                },
            }
            public_analysis.write_text(json.dumps(public_snapshot), encoding='utf-8')
            public_result = compare_analysis(headers=reader_headers)
            assert public_result['available'] and public_result['basis'] == [' 论文正文 ']
            assert public_result['questions'][0]['answer'] == '现有回答'
            assert public_result['questions'][0]['evidence'] == ['证据']
            assert public_result['questions'][-1]['number'] == 10
            public_analysis.write_text(json.dumps({**public_snapshot, 'used_highlights': 2**53 + 1}), encoding='utf-8')
            assert compare_analysis(native=False)['used_highlights'] == 2**53 + 1
            public_analysis.write_text(json.dumps(public_snapshot), encoding='utf-8')
            paper_analysis_api.revise_analysis_answers('demo', {'q1': '管理员个人答案'}, SimpleNamespace(id=user_id))
            assert compare_analysis()['questions'][0]['answer'] == '管理员个人答案'
            assert compare_analysis(headers=reader_headers) == public_result
            compare_analysis(403, native=False, headers={})

            assert compare_faq() == {'items': [], 'editable': True}
            assert compare_faq(headers=reader_headers) == {'items': [], 'editable': False}
            question = {'question': '怎么验证？', 'answer': '按原接口保存，再通过 Node.js 读取。', 'in_faq': False}
            auth_json = {**auth_headers, 'Content-Type': 'application/json'}
            status, result, content = http(port, 'POST', url + 'faq', body=json.dumps(question), headers=auth_json)
            assert status == 200 and result.get('X-CodeYun-Paper-Faq') is None
            created = json.loads(content)
            assert compare_faq(headers=reader_headers) == {'items': [created], 'editable': False}
            read_only = {**reader_headers, 'Content-Type': 'application/json'}
            assert http(port, 'POST', url + 'faq', body=json.dumps(question), headers=read_only)[0] == 403
            edit_url = url + 'faq/' + created['id']
            assert http(port, 'PUT', edit_url, body=json.dumps(question), headers=auth_json)[0] == 409
            edit = {**question, 'answer': '更新后的正文', 'base_version': created['version']}
            status, _, content = http(port, 'PUT', edit_url, body=json.dumps(edit), headers=auth_json)
            assert status == 200
            updated = json.loads(content)
            assert compare_faq()['items'] == [updated]
            snapshot = source / 'paper_faq.json'
            snapshot.write_text(json.dumps({'items': [{**updated, 'legacy': 2**53 + 1}]}), encoding='utf-8')
            assert compare_faq(native=False)['items'][0]['legacy'] == 2**53 + 1
            snapshot.write_text(json.dumps({'items': [updated]}), encoding='utf-8')
            compare_faq(403, native=False, headers={})
            internal = {**auth_headers, 'Accept': paper_faq_api.FAQ_READ_MEDIA_TYPE, 'X-Forwarded-Proto': 'https'}
            assert compare_faq(headers=internal) == {'items': [updated], 'editable': True}

            highlight_path = url + 'highlights/h1'
            highlight = {'id': 'h1', 'block': 'intro', 'lang': 'zh', 'text': '标注', 'note': '管理员笔记'}
            assert compare_highlights() == {'items': [], 'editable': True}
            assert http(port, 'PUT', highlight_path, body=json.dumps(highlight), headers=auth_json)[0] == 200
            assert compare_highlights(headers=reader_headers) == {'items': [], 'editable': True}
            reader_highlight = {**highlight, 'note': '普通读者笔记'}
            assert http(port, 'PUT', highlight_path, body=json.dumps(reader_highlight), headers=read_only)[0] == 200
            assert compare_highlights(headers=reader_headers)['items'][0]['note'] == reader_highlight['note']
            assert compare_highlights()['items'][0]['note'] == highlight['note']
            private_headers = {**reader_headers, 'Accept': paper_highlights_api.HIGHLIGHTS_READ_MEDIA_TYPE,
                               'X-Forwarded-Proto': 'https'}
            assert compare_highlights(headers=private_headers)['items'][0]['note'] == reader_highlight['note']
            compare_highlights(403, native=False, headers={})
            assert http(port, 'DELETE', highlight_path, headers=reader_headers)[0] == 200
            assert compare_highlights(headers=reader_headers) == {'items': [], 'editable': True}

            for path in ('pdf', 'zh', 'refs/1.pdf'):
                compare(path, 200, native=True)
                compare(path, 206, native=True, headers={**auth_headers, 'Range': 'bytes=1-5'})
                compare(path, 206, headers={**auth_headers, 'Range': 'bytes=-5'})
            compare('refs/2.pdf', 404)
            compare('refs/not-an-integer.pdf', 422)
            compare('pdf', 403, headers={})
            figure_path = 'html/assets/figures/figure.png'
            status, headers, cold_image = http(port, 'GET', url + figure_path, headers=auth_headers)
            assert status == 200 and headers['X-CodeYun-Paper-Media'] == 'nodejs'
            cached, compressed = compare(figure_path, 200, native=True)
            assert compressed == cold_image
            original, full = compare(figure_path + '?full=1', 200, native=True)
            assert cached['Content-Type'] == 'image/webp'
            assert original['Content-Type'] == 'image/png'
            assert cached['Cache-Control'] == original['Cache-Control'] == 'private, max-age=86400'
            assert full == original_figure.read_bytes() and len(compressed) < len(full)
            compare(figure_path, 206, native=True, headers={**auth_headers, 'Range': 'bytes=4-9', 'If-Range': cached['ETag']})
            compare(figure_path + '?full=1', 206, native=True, headers={**auth_headers, 'Range': 'bytes=4-9'})
            compare(figure_path + '?full=invalid', 422)
            compare('html/assets/missing.png', 404)
            compare(figure_path, 403, headers={})

            data = compare_references(projected=True)
            assert data['r1'] == {**citations['r1'], 'metrics': {'citations': 42}, 'paper': 'related-paper'}
            assert data['r2'] == {**citations['r2'], 'metrics': None, 'pdf': False}
            assert data['__proto__'] == {**citations['__proto__'], 'metrics': None}
            assert data['r4']['pdf'] == [] and data['r5']['pdf'] is False
            (source / 'refs' / '1.pdf').unlink()
            assert compare_references(projected=True)['r1']['pdf'] is False
            compare_references(403, headers={})
            reference_type = paper_files_api.PAPER_REFERENCES_MEDIA_TYPE
            headers = {**auth_headers, 'Accept': reference_type, 'X-Forwarded-Proto': 'https'}
            assert compare_references(projected=True, headers=headers)['r1']['metrics'] == {'citations': 42}
            references.write_text(json.dumps({'r1': {**citations['r1'], 'legacy': 2**53 + 1}}), encoding='utf-8')
            assert compare_references()['r1']['legacy'] == 2**53 + 1
            references.write_text(json.dumps({'r1': {'summary': 'x' * paper_files_api.PAPER_REFERENCES_MAX_BYTES}}),
                                  encoding='utf-8')
            assert len(compare_references()['r1']['summary']) == paper_files_api.PAPER_REFERENCES_MAX_BYTES
            references.unlink()
            assert compare_references(projected=True) == {}
            references.write_text(json.dumps(citations), encoding='utf-8')

            status, headers, _ = http(port, 'GET', url + 'pdf', headers={**auth_headers, 'Accept': media_type})
            assert status == 200 and headers['Content-Type'] == 'application/pdf'
            status, headers, _ = http(upstream, 'GET', url + 'pdf',
                                      headers={**auth_headers, 'Accept': media_type, 'X-Forwarded-Proto': 'https'})
            assert status == 200 and headers['Content-Type'] == 'application/pdf'
            status, headers, _ = http(port, 'GET', url + figure_path, headers={**auth_headers, 'Accept': media_type})
            assert status == 200 and headers['Content-Type'] == 'image/webp'
            legacy = True
            compare('pdf', 200)
            compare(figure_path + '?full=1', 200)
            compare_references()
            compare_faq(native=False)
            assert compare_highlights(native=False)['items'][0]['note'] == highlight['note']
            assert compare_analysis(native=False)['questions'][0]['answer'] == '管理员个人答案'
            assert compare_article(native=False) == article_result
            assert compare_catalog('/demo', native=False) == detail
            assert compare_catalog(native=False)['collections'] == groups
            legacy = False
            assert http(port, 'DELETE', edit_url + '?base_version=' + updated['version'], headers=auth_headers)[0] == 200
            assert compare_faq(headers=reader_headers) == {'items': [], 'editable': False}
            with Session(engine) as session:
                session.get(User, user_id).is_superuser = False
                save_feature_access_policy_overrides(session, subject_type='user', subject_user_id=user_id,
                                                     overrides={'paper-research.papers': 'deny'})
                session.commit()
            compare('pdf', 403)
            compare(figure_path + '?full=1', 403)
            compare_references(403)
            compare_faq(403, native=False)
            compare_highlights(403, native=False)
            compare_analysis(403, native=False)
            compare_article(403, native=False)
            compare_catalog('/demo', 403, native=False, headers=auth_headers)
            compare_catalog(expected=403, native=False, headers=auth_headers)
            with Session(engine) as session:
                save_feature_access_policy_overrides(session, subject_type='anonymous',
                                                     overrides={'paper-research': 'allow', 'paper-research.papers': 'allow'})
                session.commit()
            assert compare_highlights(native=False, headers={}) == {'items': [], 'editable': False}
            assert compare_analysis(headers={}) == public_result
        finally:
            candidate.stop_worker(worker)
            engine.dispose()


def test_node_pdf_search_matches_python_unicode_pages_and_access(monkeypatch, tmp_path):
    from backend.core.library import pdf_ocr, pdf_reading, pdf_storage

    monkeypatch.setattr(auth, 'SECRET_KEY', secrets.token_hex(32))
    settings = SimpleNamespace(data_dir=tmp_path)
    monkeypatch.setattr(pdf_ocr, 'get_settings', lambda: settings)
    monkeypatch.setattr(pdf_storage, 'get_settings', lambda: settings)
    source = tmp_path / 'fixture.pdf'
    source.write_bytes(b'%PDF fixture')
    folder = pdf_ocr.pdf_ocr_cache_directory(source, 'search-fixture')
    folder.mkdir(parents=True)

    def page(number, *paragraphs):
        (folder / f'{number}.json').write_text(json.dumps({
            'lines': [{'line_id': number, 'text': text} for number, text in enumerate(paragraphs)],
        }, ensure_ascii=False), encoding='utf-8')

    page(1, '🙂' * 32 + '𠀀 A ' + '尾' * 45, '边', '界')
    (folder / '2.json').write_text('{malformed}', encoding='utf-8')
    page(3, '𠀀a' * 62)
    engine = create_engine(f'sqlite:///{(tmp_path / "pdf-search.sqlite").as_posix()}')
    for model in (User, PdfDocument, PdfBookshelfPlacement, ResourceAccessGrant):
        model.__table__.create(engine)
    with Session(engine) as session:
        owner = User(username='pdf-search-owner', hashed_password='unused', is_active=True)
        outsider = User(username='pdf-search-outsider', hashed_password='unused', is_active=True)
        session.add_all([owner, outsider])
        session.flush()
        first = {'Authorization': f'Bearer {auth.create_user_access_token(owner)}'}
        other = {'Authorization': f'Bearer {auth.create_user_access_token(outsider)}'}
        session.add(PdfDocument(numeric_id=71, owner_user_id=owner.id, source_entry_id=pdf_api.PDF_HOSTED_ENTRY_ID,
                                source_absolute_path=str(source), content_hash='search-fixture',
                                metadata_json={'page_count': 4}))
        session.add(PdfDocument(numeric_id=72, owner_user_id=owner.id, source_entry_id='legacy-device',
                                metadata_json={'page_count': 4}))
        session.commit()

    def sessions():
        with Session(engine) as session:
            yield session

    app = FastAPI()
    app.add_api_route('/api/pdf-documents/{pdf_id}/search', pdf_api.search_pdf_document)
    app.dependency_overrides[auth.get_session] = sessions
    revision, _ = release_content(candidate.ROOT)
    node = candidate.node_script_command(candidate.ROOT / candidate.SERVER_FILE)[0]
    with serve(app) as upstream:
        with socket.socket() as address:
            address.bind(('127.0.0.1', 0))
            port = address.getsockname()[1]
        release = candidate.SlotRelease(revision, node, {}, python_port=upstream, default_api=True)
        worker = candidate.start_worker(release, candidate.ROOT, port)
        try:
            def compare(query, headers=first, status=200, *, native=True, number=71):
                path = f'/api/pdf-documents/{number}/search?' + urlencode(query)
                original = http(upstream, 'GET', path, headers=headers)
                actual = http(port, 'GET', path, headers=headers)
                assert original[0] == actual[0] == status
                assert json.loads(actual[2]) == json.loads(original[2])
                assert actual[1].get('X-CodeYun-PDF-Search') == ('typescript' if native else None)
                return json.loads(actual[2])

            params = {'q': '𠀀\x1cA'}
            compare(params, {}, 403, native=False)
            compare(params, other, 403, native=False)
            compare(params, first, 422, native=False, number=72)
            compare({**params, 'start': 4, 'end': 2}, first, 422, native=False)
            compare({'q': '字' * 121}, first, 422, native=False)
            result = compare(params)
            assert result['total'] == 63 and result['indexed_pages'] == 2 and result['scope_pages'] == 4
            assert result['hits'][0] == {'page': 1, 'occurrence': 0, 'block': 0, 'start': 8, 'end': 74,
                                        'snippet': '🙂' * 24 + '𠀀a' + '尾' * 40}
            assert len(result['hits']) == 50
            remainder = compare({**params, 'offset': 50})
            assert len(remainder['hits']) == 13 and remainder['hits'][0]['occurrence'] == 49
            assert compare({'q': '边界'})['total'] == 0
            assert compare({'q': '\x1c'})['indexed_pages'] == 3
            with monkeypatch.context() as scope:
                scope.setattr(pdf_api, 'PDF_SEARCH_MAX_BYTES', 300)
                assert compare(params, native=False) == result
            with monkeypatch.context() as scope:
                scope.delattr(pdf_reading, 'get_pdf_search_scope')
                scope.setattr(pdf_reading, 'search_pdf_document', lambda *_: result)
                assert compare(params, native=False) == result
            assert compare({**params, 'offset': 2**53 + 1}, native=False)['hits'] == []

            with Session(engine) as session:
                grant = ResourceAccessGrant(resource_type='pdf', resource_id='71', subject_key='anonymous',
                                            subject_type='anonymous', role='viewer')
                session.add(grant)
                session.flush()
                grant_id = grant.id
                session.commit()
            assert compare(params, {}) == result
            page(1, '替换')
            page(4, '𠀀a')
            updated = compare(params, {})
            assert updated['total'] == 63 and [item['page'] for item in updated['pages']] == [3, 4]
            with Session(engine) as session:
                session.delete(session.get(ResourceAccessGrant, grant_id))
                session.commit()
            compare(params, {}, 403, native=False)
        finally:
            candidate.stop_worker(worker)
            engine.dispose()


def test_hosted_pdf_stream_preserves_token_permissions_ranges_and_fallback(monkeypatch, tmp_path):
    from sqlmodel import SQLModel
    from backend.core.library import pdf_outline_sync, pdf_storage
    from backend.db import get_session

    monkeypatch.setattr(pdf_api, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(pdf_storage, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(pdf_outline_sync, 'renew_outline_reader', lambda _id: None)
    root = tmp_path / 'pdf-documents'
    content = b'%PDF-1.4\nfixture\n%%EOF\n'
    digest = sha256(content).hexdigest()
    path = root / 'user_1' / f'{digest}.pdf'
    path.parent.mkdir(parents=True)
    path.write_bytes(content)
    legacy_path = root / 'older.pdf'
    legacy_path.write_bytes(content)

    engine = create_engine(f'sqlite:///{(tmp_path / "pdf.sqlite").as_posix()}')
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(User(id=1, username='pdf-fixture-owner', hashed_password='unused', is_active=True))
        for number, filename, file_hash in [(71, path, digest), (72, legacy_path, None)]:
            db.add(PdfDocument(numeric_id=number, owner_user_id=1, title='中文书.pdf',
                               source_entry_id=pdf_api.PDF_HOSTED_ENTRY_ID, source_device_id='fixture',
                               source_absolute_path=str(filename), content_hash=file_hash))
            db.add(ResourceAccessGrant(resource_type='pdf', resource_id=str(number), subject_key='anonymous',
                                       subject_type='anonymous', role='viewer'))
        db.commit()

    app = FastAPI()
    app.add_api_route('/api/pdf-documents/{pdf_id}/content', pdf_api.get_pdf_content)
    app.add_api_route('/api/pdf-documents/{pdf_id}/content-url', pdf_api.get_pdf_content_url, methods=['POST'])
    old_python = False

    def session_override():
        with Session(engine) as db:
            yield db

    app.dependency_overrides[get_session] = session_override

    @app.middleware('http')
    async def simulate_previous_adapter(request, call_next):
        if old_python:
            request.scope['headers'] = [(key, val) for key, val in request.scope['headers'] if key != b'accept']
        return await call_next(Request(request.scope, request.receive))

    revision, _ = release_content(candidate.ROOT)
    node = candidate.node_script_command(candidate.ROOT / candidate.SERVER_FILE)[0]
    try:
        with serve(app) as upstream:
            release = candidate.SlotRelease(revision, node, {}, python_port=upstream, default_api=True,
                                            hosted_pdf_root=str(root))
            with socket.socket() as address:
                address.bind(('127.0.0.1', 0))
                port = address.getsockname()[1]
            worker = candidate.start_worker(release, candidate.ROOT, port)
            try:
                def content_url(number):
                    status, _, data = http(port, 'POST', f'/api/pdf-documents/{number}/content-url')
                    assert status == 200, data
                    return json.loads(data)['url']

                def compare(url, expected, *, native=False, headers=None, method='GET'):
                    status, original, payload = http(upstream, method, url, headers=headers or {})
                    actual, result, body = http(port, method, url, headers=headers or {})
                    assert actual == status == expected
                    assert body == payload
                    assert result.get('X-CodeYun-PDF-Media') == ('nodejs' if native else None)
                    for key in ('Content-Type', 'Content-Length', 'Content-Disposition', 'ETag',
                                'Last-Modified', 'Accept-Ranges', 'Content-Range', 'Allow'):
                        assert result.get(key) == original.get(key), key
                    return result

                url = content_url(71)
                headers = compare(url, 200, native=True)
                assert headers['Content-Disposition'].startswith("inline; filename*=utf-8''")
                compare(url, 206, native=True, headers={'Range': 'bytes=2-6', 'If-Range': headers['ETag']})
                compare(url, 200, native=True, headers={'Range': 'bytes=2-6', 'If-Range': '"stale"'})
                compare(url, 206, headers={'Range': 'bytes=-3'})
                compare(url, 416, headers={'Range': 'bytes=999-'})
                compare(url, 405, method='HEAD')
                compare(content_url(72), 200)
                compare(url.replace('/71/', '/72/'), 401)
                compare('/api/pdf-documents/71/content?token=invalid', 401)
                assert http(port, 'GET', '/api/pdf-documents/71/content')[0] == 422

                internal = {'Accept': pdf_api.PDF_FILE_MEDIA_TYPE}
                assert http(upstream, 'GET', url, headers=internal)[1]['Content-Type'] == pdf_api.PDF_FILE_MEDIA_TYPE
                assert http(upstream, 'GET', url, headers={**internal, 'X-Forwarded-Proto': 'https'})[2] == content
                assert http(port, 'GET', url, headers={**internal, 'Range': 'bytes=-3'})[2] == content[-3:]
                assert http(port, 'GET', url, headers=internal)[2] == content
                old_python = True
                compare(url, 200)
                old_python = False
                with Session(engine) as db:
                    grant = db.exec(ResourceAccessGrant.__table__.select().where(
                        ResourceAccessGrant.resource_id == '71')).first()
                    db.delete(db.get(ResourceAccessGrant, grant.id))
                    db.commit()
                status, revoked, _ = http(upstream, 'GET', url)
                assert status in (403, 404)
                assert revoked.get('X-CodeYun-PDF-Media') is None
                compare(url, status)
            finally:
                candidate.stop_worker(worker)
    finally:
        engine.dispose()


def test_music_job_media_preserves_fastapi_downloads_and_legacy_fallback(monkeypatch, tmp_path):
    monkeypatch.setattr(music_service, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    scores = tmp_path / 'transcriptions'
    monkeypatch.setattr(music_service, 'TRANSCRIPTION_ROOT', scores)
    job_id = 'fixture-media'
    music_service._upsert_job({'job_id': job_id, 'status': 'completed', 'engine': 'demucs'})
    jobs = music_service.music_storage_path() / 'jobs'
    job = jobs / job_id
    job.mkdir(parents=True, exist_ok=True)
    original = job / 'original.mp3'
    original.write_bytes(b'0123456789')
    demucs_log = job / 'demucs.log'
    log_bytes = '分轨完成\n'.encode()
    demucs_log.write_bytes(log_bytes)
    log_jobs = (
        ('fixture-separator', 'audio_separator_6s', 'audio-separator.log'),
        ('fixture-humming', 'basic_pitch_humming', 'humming-transcription.log'),
    )
    for other_id, engine, filename in log_jobs:
        music_service._upsert_job({'job_id': other_id, 'status': 'completed', 'engine': engine})
        directory = jobs / other_id
        directory.mkdir(parents=True, exist_ok=True)
        (directory / filename).write_bytes(log_bytes)
    music_service._upsert_job({'job_id': 'fixture-no-log', 'status': 'completed', 'engine': 'demucs'})
    score = scores / 'take'
    score.mkdir(parents=True)
    (score / '乐谱.mid').write_bytes(b'MThd0123456789')
    (score / 'private.mid').write_bytes(b'unlisted')
    (score / 'score-manifest.json').write_text(
        json.dumps({'job_id': job_id, 'files': {'midi': '乐谱.mid'}}), encoding='utf-8',
    )
    prefix = f'/api/music-tools/jobs/{job_id}'
    audio_url = f'{prefix}/audio/original'
    score_url = f'{prefix}/score/file/%E4%B9%90%E8%B0%B1.mid'
    log_url = f'{prefix}/log'
    app = FastAPI()
    app.include_router(music_router, prefix='/api/music-tools')
    app_requests = []
    legacy = False

    @app.middleware('http')
    async def observe(request, call_next):
        accept = request.headers.get('accept')
        app_requests.append((request.url.path, accept, request.headers.get('authorization')))
        if legacy and accept == MUSIC_FILE_MEDIA_TYPE:
            request.scope['headers'] = [(key, val) for key, val in request.scope['headers'] if key != b'accept']
        return await call_next(Request(request.scope, request.receive))

    revision, _ = release_content(candidate.ROOT)
    node = candidate.node_script_command(candidate.ROOT / candidate.SERVER_FILE)[0]
    with serve(app) as upstream:
        release = candidate.SlotRelease(revision, node, {}, python_port=upstream, default_api=True,
                                        music_media={'audio': str(jobs), 'score': str(scores)})
        with socket.socket() as address:
            address.bind(('127.0.0.1', 0))
            port = address.getsockname()[1]
        worker = candidate.start_worker(release, candidate.ROOT, port)
        try:
            def compare(path, expected, *, native=False, method='GET', headers=None):
                kwargs = {'headers': headers or {}}
                status, baseline, payload = http(upstream, method, path, **kwargs)
                actual, result, body = http(port, method, path, **kwargs)
                assert actual == status == expected
                assert body == payload
                assert result.get('X-CodeYun-Music-Media') == ('nodejs' if native else None)
                for field in ('Content-Type', 'Content-Length', 'Content-Disposition', 'Last-Modified', 'ETag',
                              'Accept-Ranges', 'Content-Range', 'Allow'):
                    assert result.get(field) == baseline.get(field), field
                return result

            validators = compare(audio_url, 200, native=True, headers={'Authorization': 'Bearer invalid-token'})
            assert app_requests[-1] == (audio_url, MUSIC_FILE_MEDIA_TYPE, 'Bearer invalid-token')
            assert compare(score_url, 200, native=True)['Content-Disposition'].startswith("attachment; filename*=utf-8''")
            compare(audio_url, 206, native=True, headers={'Range': 'bytes=2-4', 'If-Range': validators['ETag']})
            compare(score_url, 206, native=True, headers={'Range': 'bytes=3-'})
            compare(audio_url, 200, native=True, headers={'Range': 'bytes=2-4', 'If-Range': '"stale"'})
            compare(audio_url, 206, headers={'Range': 'bytes=-3'})
            compare(audio_url, 416, headers={'Range': 'bytes=10-'})
            compare(audio_url, 400, headers={'Range': 'invalid'})
            compare(audio_url, 405, method='HEAD')
            compare(audio_url, 405, method='POST')
            compare(f'{prefix}/score/file/private.mid', 404)
            compare(f'{prefix}/audio/vocals', 404)
            compare('/api/music-tools/jobs/missing/audio/original', 404)
            log_headers = compare(log_url, 200, native=True)
            assert log_headers['Content-Type'] == 'text/plain; charset=utf-8'
            assert log_headers['Content-Disposition'] == 'attachment; filename="demucs.log"'
            compare(log_url, 206, native=True, headers={'Range': 'bytes=0-2', 'If-Range': log_headers['ETag']})
            compare(log_url, 206, headers={'Range': 'bytes=-3'})
            compare(log_url, 405, method='HEAD')
            compare('/api/music-tools/jobs/missing/log', 404)
            compare('/api/music-tools/jobs/fixture-no-log/log', 404)
            for other_id, _, filename in log_jobs:
                headers = compare(f'/api/music-tools/jobs/{other_id}/log', 200, native=True)
                assert headers['Content-Disposition'] == f'attachment; filename="{filename}"'

            # An external request for the internal representation still gets the ordinary file.
            external = {'Accept': MUSIC_FILE_MEDIA_TYPE, 'Host': 'codeyun.test'}
            compare(audio_url, 200, native=True, headers=external)
            proxy_headers = {'Accept': MUSIC_FILE_MEDIA_TYPE, 'X-Forwarded-For': '203.0.113.11'}
            assert http(upstream, 'GET', audio_url, headers=proxy_headers)[2] == b'0123456789'
            assert http(upstream, 'GET', log_url, headers=proxy_headers)[2] == log_bytes
            assert http(port, 'GET', audio_url, headers={'Accept': MUSIC_FILE_MEDIA_TYPE, 'Range': 'bytes=-3'})[2] == b'789'

            original.write_bytes(b'updated')
            compare(audio_url, 200, native=True)
            demucs_log.write_bytes(b'')
            assert compare(log_url, 200, native=True)['Content-Length'] == '0'
            assert compare(log_url, 200, native=True)['ETag'] != log_headers['ETag']
            legacy = True
            compare(audio_url, 200)
            compare(log_url, 200)
        finally:
            candidate.stop_worker(worker)


def test_music_score_views_match_python_manifest_order_and_file_urls(monkeypatch, tmp_path):
    monkeypatch.setattr(music_service, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    root = tmp_path / 'transcriptions'
    monkeypatch.setattr(music_service, 'TRANSCRIPTION_ROOT', root)
    job_id = 'fixture-score-views'
    music_service._upsert_job({'job_id': job_id, 'status': 'completed', 'engine': 'demucs'})
    filename = "乐谱 (take!) %'.mid"
    for directory, mtime, manifest in (
        ('early', 1000, {'kind': 'piano', 'files': {'midi': filename}}),
        ('later', 2000, {'id': ' second ', 'kind': 'ensemble', 'tempo_bpm': True, 'measures': 42,
                         'beats_per_bar': False, 'files': {'missing': 'no.mid', 'midi': filename}}),
        ('unavailable', 3000, {'kind': 'unavailable', 'files': {'midi': 'no.mid'}}),
    ):
        entry = root / directory
        entry.mkdir(parents=True)
        (entry / 'score-manifest.json').write_text(json.dumps({'job_id': job_id, **manifest}), encoding='utf-8')
        if directory != 'unavailable':
            (entry / filename).write_bytes(b'MThd')
        os.utime(entry, (mtime, mtime))

    app = FastAPI()
    app.include_router(music_router, prefix='/api/music-tools')
    version, _ = release_content(candidate.ROOT)
    node = candidate.node_script_command(candidate.ROOT / candidate.SERVER_FILE)[0]
    prefix = f'/api/music-tools/jobs/{job_id}'
    media_type = music_api.MUSIC_SCORE_VIEW_MEDIA_TYPE
    native = 'X-CodeYun-Music-Score-View'
    with serve(app) as upstream:
        release = candidate.SlotRelease(version, node, {}, python_port=upstream, default_api=True)
        with socket.socket() as address:
            address.bind(('127.0.0.1', 0))
            port = address.getsockname()[1]
        worker = candidate.start_worker(release, candidate.ROOT, port)
        try:
            def compare(path, status=200, *, projected=True):
                baseline = http(upstream, 'GET', path)
                actual = http(port, 'GET', path)
                assert actual[0] == baseline[0] == status
                assert actual[1].get(native) == ('typescript' if projected else None)
                assert actual[1].get('Cache-Control') == baseline[1].get('Cache-Control')
                assert actual[1].get('Content-Type') == baseline[1].get('Content-Type')
                assert json.loads(actual[2]) == json.loads(baseline[2])
                return json.loads(actual[2])

            scores = compare(f'{prefix}/scores')['scores']
            assert [item['id'] for item in scores] == ['second', 'early']
            assert scores[0]['files'][0]['url'] == f'{prefix}/score/file/{quote(filename)}'
            assert type(scores[0]['tempo_bpm']) is int and scores[0]['tempo_bpm'] == 1
            assert type(scores[0]['beats_per_bar']) is int and scores[0]['beats_per_bar'] == 0
            assert http(port, 'GET', scores[0]['files'][0]['url'])[2] == b'MThd'
            assert compare(f'{prefix}/score?kind=piano')['id'] == 'early'
            assert compare(f'{prefix}/score', 404, projected=False)['detail'] == 'Score files not found'
            assert compare(f'{prefix}/score?kind=unknown', 404, projected=False)['detail'] == 'Score not found'
            assert compare('/api/music-tools/jobs/unknown/scores', 404, projected=False)['detail'] == 'Music job not found'
            assert http(port, 'POST', f'{prefix}/scores')[0] == 405

            snapshot = http(upstream, 'GET', f'{prefix}/scores', headers={'Accept': media_type})
            assert snapshot[1]['Content-Type'] == media_type
            inputs = json.loads(snapshot[2])['value']
            assert inputs[0] is None and 'url' not in inputs[1]['files'][0]
            external = {'Accept': media_type, 'Host': 'codeyun.test'}
            assert json.loads(http(upstream, 'GET', f'{prefix}/scores', headers=external)[2]) == {'scores': scores}

            (root / 'later' / filename).unlink()
            assert [item['id'] for item in compare(f'{prefix}/scores')['scores']] == ['early']
            with monkeypatch.context() as changes:
                changes.setattr(music_api, 'MUSIC_SCORE_VIEW_MAX_BYTES', 1)
                compare(f'{prefix}/scores', projected=False)
            large_count = 2**53 + 1
            (root / 'early' / 'score-manifest.json').write_text(json.dumps({
                'job_id': job_id, 'kind': 'piano', 'measures': large_count, 'files': {'midi': filename},
            }), encoding='utf-8')
            detail = compare(f'{prefix}/score?kind=piano', projected=False)
            assert detail['measures'] == large_count
            (root / 'early' / 'score-manifest.json').write_text(json.dumps({
                'job_id': job_id, 'kind': 'piano', 'files': {'midi': filename},
            }), encoding='utf-8')
            old_detail = music_service.get_music_job_score(job_id, kind='piano')
            with monkeypatch.context() as changes:
                changes.delattr(music_service, 'get_music_job_score_inputs')
                changes.setattr(music_service, 'get_music_job_score', lambda job_id, kind: old_detail)
                assert compare(f'{prefix}/score?kind=piano', projected=False)['id'] == 'early'
        finally:
            candidate.stop_worker(worker)


def test_video_vtt_download_matches_python_bytes_and_current_permissions(monkeypatch, tmp_path):
    monkeypatch.setattr(auth, 'SECRET_KEY', secrets.token_hex(32))
    monkeypatch.setattr(video_study, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    User.__table__.create(engine)
    with Session(engine) as session:
        reader = User(username='vtt-reader', hashed_password='unused', is_active=True)
        session.add(reader)
        session.flush()
        user_id = reader.id
        credentials = {'Authorization': f'Bearer {auth.create_user_access_token(reader)}'}
        session.commit()

    def sessions():
        with Session(engine) as session:
            yield session

    video_id = 'BV17C4P6CE5f'
    directory = video_study.study_directory(video_id)
    directory.mkdir(parents=True)
    (directory / 'media.json').write_text(json.dumps({'title': 'Fixture', 'duration': 3662}), encoding='utf-8')
    segments = [
        {'start': -0.0015, 'end': 0.0005, 'text': '中文 😀\n第二行'},
        {'start': 0.0025, 'end': 59.9996, 'text': 'A'},
        {'start': 3599.9998, 'end': 3661.001, 'text': 'B'},
    ]
    subtitle = directory / 'subtitles.json'
    subtitle.write_text(json.dumps({'source': 'fixture', 'segments': segments}), encoding='utf-8')
    app = FastAPI()
    app.include_router(video_api.router, prefix='/api/video-study')
    app.dependency_overrides[auth.get_session] = sessions
    path = f'/api/video-study/{video_id}/subtitles.vtt'
    media_type = video_api.VTT_SNAPSHOT_MEDIA_TYPE
    native = 'X-CodeYun-Video-Vtt'
    revision, _ = release_content(candidate.ROOT)
    node = candidate.node_script_command(candidate.ROOT / candidate.SERVER_FILE)[0]
    with serve(app) as upstream:
        release = candidate.SlotRelease(revision, node, {}, python_port=upstream, default_api=True)
        with socket.socket() as address:
            address.bind(('127.0.0.1', 0))
            port = address.getsockname()[1]
        worker = candidate.start_worker(release, candidate.ROOT, port)
        try:
            def compare(url=path, *, headers=credentials, status=200, projected=True):
                baseline = http(upstream, 'GET', url, headers=headers)
                actual = http(port, 'GET', url, headers=headers)
                assert actual[0] == baseline[0] == status
                assert actual[2] == baseline[2]
                assert actual[1].get(native) == ('typescript' if projected else None)
                for name in ('Content-Type', 'Content-Length', 'Content-Disposition', 'WWW-Authenticate', 'Cache-Control'):
                    assert actual[1].get(name) == baseline[1].get(name)
                return actual[2]

            assert compare().decode() == ('WEBVTT\n\n-1:59:59.998 --> 00:00:00.000\n中文 😀\n第二行\n\n'
                                         '00:00:00.002 --> 00:01:00.000\nA\n\n'
                                         '01:00:00.000 --> 01:01:01.001\nB\n')
            compare(headers={}, status=401, projected=False)
            compare('/api/video-study/BV0000000000/subtitles.vtt', status=404, projected=False)
            forwarded = {**credentials, 'Accept': media_type, 'Host': 'codeyun.test'}
            assert http(upstream, 'GET', path, headers=forwarded)[1]['Content-Type'] == 'text/vtt; charset=utf-8'
            assert http(port, 'GET', path, headers=forwarded)[1][native] == 'typescript'

            reviewed = directory / 'reviewed-subtitles.json'
            reviewed_segments = [{**segments[0], 'text': '已复核'}]
            reviewed.write_text(json.dumps({'base_sha256': sha256(subtitle.read_bytes()).hexdigest(),
                                            'source': 'reviewed', 'segments': reviewed_segments}), encoding='utf-8')
            assert '已复核' in compare().decode()
            with monkeypatch.context() as changes:
                changes.setattr(video_api, 'VTT_SNAPSHOT_MAX_BYTES', 1)
                compare(projected=False)
            with monkeypatch.context() as changes:
                changes.setattr(video_api, 'VTT_SNAPSHOT_MEDIA_TYPE', 'application/x-legacy-fixture')
                compare(projected=False)

            subtitle.write_text(json.dumps({'source': 'fixture', 'segments': []}), encoding='utf-8')
            assert compare() == b'WEBVTT\n\n'
            subtitle.write_text(json.dumps({'source': 'legacy', 'segments': [
                {'start': True, 'end': 2, 'text': '兼容旧数据'},
            ]}), encoding='utf-8')
            assert b'00:00:01.000' in compare(projected=False)
            with Session(engine) as session:
                session.delete(session.get(User, user_id))
                session.commit()
            compare(status=401, projected=False)
        finally:
            candidate.stop_worker(worker)


def test_video_files_preserve_scoped_tickets_ranges_and_external_storage(monkeypatch, tmp_path):
    secret = secrets.token_hex(32)
    monkeypatch.setattr(auth, 'SECRET_KEY', secret)
    monkeypatch.setattr(video_api, 'SECRET_KEY', secret)
    monkeypatch.setattr(video_study, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    video_id, external_id = 'BV17C4P6CE5f', 'BV1234567890'
    directory = video_study.study_directory(video_id)
    directory.mkdir(parents=True)
    managed = directory / 'video.mp4'
    managed.write_bytes(b'0123456789')
    external = tmp_path / 'source.mp4'
    external.write_bytes(b'external video')
    (directory / 'media.json').write_text(json.dumps({'video_path': str(managed)}), encoding='utf-8')
    outside = video_study.study_directory(external_id)
    outside.mkdir()
    (outside / 'media.json').write_text(json.dumps({'video_path': str(external), 'media_root': str(tmp_path)}),
                                        encoding='utf-8')
    frame_id = '1' * 32
    for owner, color in [(1, 'red'), (2, 'green')]:
        frames = directory / 'keyframes' / str(owner)
        frames.mkdir(parents=True)
        Image.new('RGB', (8, 8), color).save(frames / f'{frame_id}.jpg')

    media_token = auth.create_access_token({'scope': 'video-study', 'video_id': video_id})
    external_token = auth.create_access_token({'scope': 'video-study', 'video_id': external_id})
    frame_tokens = [auth.create_access_token({'scope': 'video-keyframes', 'video_id': video_id, 'owner_id': owner})
                    for owner in (1, 2)]
    media_path = f'/api/video-study/{video_id}/media'
    frame_path = f'/api/video-study/{video_id}/keyframes/{frame_id}/image'
    play = f'{media_path}?ticket={media_token}'
    frame = f'{frame_path}?ticket={frame_tokens[0]}'
    app = FastAPI()
    app.include_router(video_api.router, prefix='/api/video-study')
    revision, _ = release_content(candidate.ROOT)
    node = candidate.node_script_command(candidate.ROOT / candidate.SERVER_FILE)[0]
    marker = 'X-CodeYun-Video-File'
    media_type = video_api.VIDEO_FILE_MEDIA_TYPE
    with serve(app) as upstream:
        release = candidate.SlotRelease(revision, node, {}, python_port=upstream, default_api=True,
                                        video_study_root=str(directory.parent))
        with socket.socket() as address:
            address.bind(('127.0.0.1', 0))
            port = address.getsockname()[1]
        worker = candidate.start_worker(release, candidate.ROOT, port)
        try:
            def compare(path, status=200, *, native=False, headers=None):
                baseline = http(upstream, 'GET', path, headers=headers or {})
                actual = http(port, 'GET', path, headers=headers or {})
                assert actual[0] == baseline[0] == status
                assert actual[2] == baseline[2]
                assert actual[1].get(marker) == ('typescript' if native else None)
                for name in ('Content-Type', 'Content-Length', 'Content-Disposition', 'Cache-Control',
                             'Accept-Ranges', 'Content-Range', 'ETag', 'Last-Modified'):
                    assert actual[1].get(name) == baseline[1].get(name)
                return actual[1], actual[2]

            playback_headers, playback_body = compare(play, native=True)
            assert playback_body == b'0123456789'
            assert playback_headers['Cache-Control'] == 'private, no-store'
            assert compare(play, 206, native=True, headers={'Range': 'bytes=1-3'})[1] == b'123'
            assert compare(play, 206, headers={'Range': 'bytes=-3'})[1] == b'789'
            assert compare(play, 206, native=True, headers={'Range': 'bytes=2-', 'If-Range': playback_headers['ETag']})[1] == b'23456789'
            image_headers, image = compare(frame, native=True)
            assert image_headers['Cache-Control'] == 'private, max-age=1200'
            assert image_headers['Content-Type'] == 'image/jpeg'
            assert compare(f'{frame_path}?ticket={frame_tokens[1]}', native=True)[1] != image
            compare(f'{media_path}?ticket={frame_tokens[0]}', 401)
            compare(f'{frame_path}?ticket={media_token}', 403)
            compare(frame.replace(video_id, external_id, 1), 403)
            compare(frame.replace(frame_id, '0' * 32, 1), 404)
            compare(media_path, 422)
            external_play = f'/api/video-study/{external_id}/media?ticket={external_token}'
            assert compare(external_play)[1] == b'external video'

            forwarded = {'Accept': media_type, 'Host': 'codeyun.test'}
            assert http(upstream, 'GET', frame, headers=forwarded)[1]['Content-Type'] == 'image/jpeg'
            assert http(port, 'GET', frame, headers=forwarded)[1][marker] == 'typescript'
            snapshot = http(upstream, 'GET', play, headers={'Accept': media_type})
            assert snapshot[1]['Content-Type'] == media_type
            assert json.loads(snapshot[2])['path'] == f'{video_id}/video.mp4'
            with monkeypatch.context() as changes:
                changes.setattr(video_api, 'VIDEO_FILE_MEDIA_TYPE', 'application/x-legacy-fixture')
                compare(play, 206, headers={'Range': 'bytes=2-'})
                compare(frame)
        finally:
            candidate.stop_worker(worker)


def test_video_group_projections_match_python_catalog_and_observe_edits(monkeypatch, tmp_path):
    monkeypatch.setattr(auth, 'SECRET_KEY', secrets.token_hex(32))
    settings = lambda: SimpleNamespace(data_dir=tmp_path)
    monkeypatch.setattr(video_study, 'get_settings', settings)
    monkeypatch.setattr(video_library, 'get_settings', settings)
    bilibili = 'BV17C4P6CE5f'
    chan = 'local-' + 'a' * 24
    titan = 'titan-' + 'b' * 24
    for video_id in (bilibili, chan):
        directory = video_study.study_directory(video_id)
        directory.mkdir(parents=True)
        (directory / 'media.json').write_text(json.dumps({'title': video_id, 'duration': 90, 'published_at': 23}), encoding='utf-8')
    monkeypatch.setattr(video_library, 'chan_resource_tree', lambda: {
        'source': 'filesystem', 'root_path': 'fixture',
        'folders': [{'id': 'fs-root', 'name': 'First', 'parent': None},
                    {'id': 'fs-child', 'name': 'Second', 'parent': 'fs-root'}],
        'items': [{'id': chan, 'parent': 'fs-root', 'title': 'Chan', 'timeline_at': 42}],
    })
    monkeypatch.setattr(video_local_series, 'titan_resource_tree', lambda: {
        'source': 'filesystem', 'folders': [], 'items': [{'id': titan, 'title': 'Titan'}],
    })
    path = video_library.library_catalog_path()
    initial = {
        'bilibili': {'folders': {'folder-fixture': {'name': 'Saved', 'parent': 'folder-removed'}},
                     'parents': {bilibili: 'folder-fixture'}, 'manual_series': {bilibili: '自定义'},
                     'collections': {'20': {'name': 'First series', 'members': [bilibili]},
                                     '3': {'name': 'Second series', 'members': ['removed', bilibili]}}},
        'chan': {'folders': {'fs-root': None, 'fs-child': {'name': 'Renamed'},
                             'fs-unknown': {'name': 'Stale', 'parent': None}}},
        'titan': {'manual_series': {titan: 'Season one'}},
    }
    path.write_text(json.dumps(initial), encoding='utf-8')
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    User.__table__.create(engine)
    with Session(engine) as session:
        user = User(username='video-library-fixture', hashed_password='unused', is_active=True)
        session.add(user)
        session.flush()
        user_id = user.id
        credentials = {'Authorization': f'Bearer {auth.create_user_access_token(user)}'}
        session.commit()

    def sessions():
        with Session(engine) as session:
            yield session

    app = FastAPI()
    app.include_router(video_api.router, prefix='/api/video-study')
    app.dependency_overrides[auth.get_session] = sessions
    prefix = '/api/video-study/groups/'
    media_type = video_api.VIDEO_GROUP_MEDIA_TYPE
    marker = 'X-CodeYun-Video-Group'
    revision, _ = release_content(candidate.ROOT)
    node = candidate.node_script_command(candidate.ROOT / candidate.SERVER_FILE)[0]
    with serve(app) as upstream:
        release = candidate.SlotRelease(revision, node, {}, python_port=upstream, default_api=True)
        with socket.socket() as address:
            address.bind(('127.0.0.1', 0))
            port = address.getsockname()[1]
        worker = candidate.start_worker(release, candidate.ROOT, port)
        try:
            def compare(group, status=200, *, native=True, headers=credentials):
                baseline = http(upstream, 'GET', prefix + group, headers=headers)
                actual = http(port, 'GET', prefix + group, headers=headers)
                assert actual[0] == baseline[0] == status
                assert actual[1].get(marker) == ('typescript' if native else None)
                assert actual[1].get('WWW-Authenticate') == baseline[1].get('WWW-Authenticate')
                assert json.loads(actual[2]) == json.loads(baseline[2])
                return json.loads(actual[2])

            catalog = compare('bilibili')
            assert [entry['id'] for entry in catalog['items'][0]['series']] == ['bilibili:20', 'bilibili:3', 'manual:自定义']
            assert catalog['folders'][0]['parent'] is None
            assert catalog['items'][0]['timeline_at'] == 23
            assert compare('chan')['items'][0] == {'id': chan, 'title': 'Chan', 'duration': 90, 'timeline_at': 42,
                                                   'parent': None, 'series': [], 'manual_series': ''}
            assert compare('chan')['folders'] == [{'id': 'fs-child', 'name': 'Renamed', 'parent': None}]
            assert compare('titan')['items'][0]['manual_series'] == 'Season one'
            compare('unknown', 422, native=False)
            compare('bilibili', 401, native=False, headers={})
            forwarded = {**credentials, 'Accept': media_type, 'Host': 'codeyun.test'}
            assert json.loads(http(upstream, 'GET', prefix + 'bilibili', headers=forwarded)[2]) == catalog

            command_headers = {**credentials, 'Content-Type': 'application/json'}
            command = json.dumps({'action': 'move', 'item_id': bilibili, 'parent': None})
            saved = http(port, 'POST', prefix + 'bilibili', headers=command_headers, body=command)
            assert saved[0] == 200 and saved[1].get(marker) is None
            assert compare('bilibili')['items'][0]['parent'] is None
            with monkeypatch.context() as changes:
                changes.setattr(video_api, 'VIDEO_GROUP_MAX_BYTES', 1)
                compare('bilibili', native=False)
            with monkeypatch.context() as changes:
                changes.setattr(video_api, 'VIDEO_GROUP_MEDIA_TYPE', 'application/x-legacy-fixture')
                compare('bilibili', native=False)
            legacy_catalog = json.loads(path.read_text(encoding='utf-8'))
            legacy_catalog['bilibili']['manual_series'][bilibili] = 2026
            path.write_text(json.dumps(legacy_catalog), encoding='utf-8')
            legacy_item = compare('bilibili', native=False)['items'][0]
            assert legacy_item['manual_series'] == 2026 and legacy_item['series'][-1]['id'] == 'manual:2026'
            with Session(engine) as session:
                session.delete(session.get(User, user_id))
                session.commit()
            compare('bilibili', 401, native=False)
        finally:
            candidate.stop_worker(worker)


def test_personal_subtitle_projection_preserves_owner_revisions_and_source_facts(monkeypatch, tmp_path):
    monkeypatch.setattr(auth, 'SECRET_KEY', secrets.token_hex(32))
    monkeypatch.setattr(video_study, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    User.__table__.create(engine)
    with Session(engine) as session:
        owner = User(username='subtitle-owner', hashed_password='unused', is_active=True)
        other = User(username='subtitle-other', hashed_password='unused', is_active=True)
        session.add_all([owner, other])
        session.flush()
        owner_id, other_id = owner.id, other.id
        credentials = {'Authorization': f'Bearer {auth.create_user_access_token(owner)}'}
        alternate = {'Authorization': f'Bearer {auth.create_user_access_token(other)}'}
        session.commit()

    def sessions():
        with Session(engine) as session:
            yield session

    video_id = 'BV17C4P6CE5f'
    directory = video_study.study_directory(video_id)
    directory.mkdir(parents=True)
    (directory / 'media.json').write_text(json.dumps({'title': 'Fixture', 'duration': 20}), encoding='utf-8')
    source = {'source': 'fixture', 'segments': [{'start': 1, 'end': 3, 'text': '原文', 'speaker': 'A',
                                               'fragments': [{'from': 0, 'to': 1, 'start': 1, 'end': 2}]}]}
    subtitle_path = directory / 'subtitles.json'
    subtitle_path.write_text(json.dumps(source), encoding='utf-8')
    (directory / f'my-subtitles-{other_id}.json').write_text(json.dumps({
        'revision': 3, 'segments': [{'text': '另一账号的旧字幕'}],
    }), encoding='utf-8')
    app = FastAPI()
    app.include_router(video_api.router, prefix='/api/video-study')
    app.dependency_overrides[auth.get_session] = sessions
    path = f'/api/video-study/{video_id}/my-subtitles'
    revision, _ = release_content(candidate.ROOT)
    node = candidate.node_script_command(candidate.ROOT / candidate.SERVER_FILE)[0]
    marker = 'X-CodeYun-Personal-Subtitle'
    media_type = video_api.PERSONAL_SUBTITLE_MEDIA_TYPE
    with serve(app) as upstream:
        release = candidate.SlotRelease(revision, node, {}, python_port=upstream, default_api=True)
        with socket.socket() as address:
            address.bind(('127.0.0.1', 0))
            port = address.getsockname()[1]
        worker = candidate.start_worker(release, candidate.ROOT, port)
        try:
            def compare(headers=credentials, status=200, *, native=True):
                baseline = http(upstream, 'GET', path, headers=headers)
                actual = http(port, 'GET', path, headers=headers)
                assert actual[0] == baseline[0] == status
                assert actual[1].get(marker) == ('typescript' if native else None)
                for name in ('WWW-Authenticate', 'Content-Type', 'Cache-Control'):
                    assert actual[1].get(name) == baseline[1].get(name)
                assert json.loads(actual[2]) == json.loads(baseline[2])
                return json.loads(actual[2])

            initial = compare()
            assert initial['revision'] == 0 and initial['segments'] == source['segments']
            other_revision = compare(alternate)
            assert other_revision['revision'] == 3 and other_revision['segments'][0]['text'] == '另一账号的旧字幕'
            assert 'fragments' not in other_revision['segments'][0]
            compare({}, 401, native=False)
            forwarded = {**credentials, 'Accept': media_type, 'Host': 'codeyun.test'}
            assert json.loads(http(upstream, 'GET', path, headers=forwarded)[2]) == initial

            command_headers = {**credentials, 'Content-Type': 'application/json'}
            edit_body = json.dumps({'revision': 0, 'texts': ['我的修改']})
            edited_status, edited_headers, edited_body = http(port, 'PUT', path, headers=command_headers, body=edit_body)
            assert edited_status == 200 and marker not in edited_headers
            updated = compare()
            assert updated == json.loads(edited_body) and updated['revision'] == 1
            assert 'fragments' not in updated['segments'][0]
            assert http(port, 'PUT', path, headers=command_headers, body=edit_body)[0] == 409
            assert compare(alternate) == other_revision
            note = json.dumps({'revision': 1, 'command': {'action': 'insert_markdown', 'text': '## 阅读备忘'}})
            saved_note = http(port, 'POST', path + '/commands', headers=command_headers, body=note)
            assert saved_note[0] == 200 and marker not in saved_note[1]
            assert compare() == json.loads(saved_note[2])

            source['segments'][0].update(start=2, speaker='B')
            subtitle_path.write_text(json.dumps(source), encoding='utf-8')
            rebased = compare()
            assert rebased['document']['sourceDigest'] != initial['document']['sourceDigest']
            assert rebased['document']['blocks'][-1]['text'] == '## 阅读备忘'
            assert rebased['segments'][0] == {'start': 2, 'end': 3, 'text': '我的修改', 'speaker': 'B'}
            with monkeypatch.context() as changes:
                changes.setattr(video_api, 'PERSONAL_SUBTITLE_MAX_BYTES', 1)
                assert compare(native=False) == rebased
            with monkeypatch.context() as changes:
                changes.setattr(video_api, 'PERSONAL_SUBTITLE_MEDIA_TYPE', 'application/x-legacy-fixture')
                assert compare(native=False) == rebased
            with Session(engine) as session:
                session.delete(session.get(User, owner_id))
                session.commit()
            compare(status=401, native=False)
        finally:
            candidate.stop_worker(worker)
            engine.dispose()


def test_open_score_details_use_current_projection_and_relay_cache_misses(monkeypatch, tmp_path):
    monkeypatch.setattr(open_score_library, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))

    def unavailable(*_args):
        raise OSError('fixture download unavailable')

    monkeypatch.setattr(open_score_library, '_download_file', unavailable)
    work, cold_work = open_score_library.list_open_score_works()[:2]
    route = f"{OPEN_SCORES_URL}/{work['id']}"
    cache = open_score_library.open_score_cache_directory()
    cache.mkdir(parents=True)
    midi = cache / f"{work['id']}.mid"
    artifact = cache / f"{work['id']}.json"
    midi.write_bytes(b'fixture MIDI')
    projection = {'parser_version': open_score_library.OPEN_SCORE_PARSER_VERSION, 'tempo_bpm': 120, 'duration': 1.25,
                  'ticks_per_beat': 480, 'parts': [{'name': '独奏', 'notes': []}], 'cached_at': 987.25, 'midi_size': 12}
    artifact.write_text(json.dumps(projection, ensure_ascii=False), encoding='utf-8')
    assert open_score_library.has_cached_open_score(work['id'])
    assert not open_score_library.has_cached_open_score(cold_work['id'])
    app = FastAPI()
    app.include_router(music_router, prefix='/api/music-tools')
    revision, _ = release_content(candidate.ROOT)
    node = candidate.node_script_command(candidate.ROOT / candidate.SERVER_FILE)[0]

    with serve(app) as upstream, socket.socket() as address:
        address.bind(('127.0.0.1', 0))
        port = address.getsockname()[1]
        address.close()
        release = candidate.SlotRelease(revision, node, {}, python_port=upstream, default_api=True,
                                        open_score_cache={'path': str(cache), 'parserVersion': projection['parser_version']})
        process = candidate.start_worker(release, candidate.ROOT, port)
        try:
            def compare(method, path, native=True, **kwargs):
                expect_status, expect_headers, expect_body = http(upstream, method, path, **kwargs)
                status, headers, body = http(port, method, path, **kwargs)
                assert status == expect_status
                assert headers.get('Allow') == expect_headers.get('Allow')
                assert headers.get(OPEN_SCORE_HEADER) == ('typescript' if native else None)
                assert json.loads(body) == json.loads(expect_body)
                return status, json.loads(body)

            assert compare('GET', route)[1]['parts'] == projection['parts']
            assert compare('GET', route + '?other=value', headers={'Authorization': 'Bearer invalid-token'})[0] == 200
            assert compare('GET', OPEN_SCORE_MISSING)[0] == 404
            assert compare('POST', route, native=False)[0] == 405
            assert compare('GET', f"{OPEN_SCORES_URL}/{cold_work['id']}", native=False)[0] == 502

            projection['duration'] = 2.75
            artifact.write_text(json.dumps(projection), encoding='utf-8')
            assert compare('GET', route)[1]['duration'] == 2.75
            projection['tempo_bpm'] = 9007199254740993
            artifact.write_text(json.dumps(projection), encoding='utf-8')
            assert compare('GET', route, native=False)[1]['tempo_bpm'] == projection['tempo_bpm']
            newer = time.time() + 5
            os.utime(midi, (newer, newer))
            assert not open_score_library.has_cached_open_score(work['id'])
            assert compare('GET', route, native=False)[0] == 502
        finally:
            candidate.stop_worker(process)


def test_node_preparation_views_track_current_evidence_and_permissions(monkeypatch, tmp_path):
    from backend.core.notes.preparation import PreparationPacket, PreparationStore
    from backend.core.notes import preparation

    monkeypatch.setattr(auth, 'SECRET_KEY', secrets.token_hex(32))
    monkeypatch.setattr(preparation, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    engine = create_engine(f'sqlite:///{(tmp_path / "preparation.sqlite").as_posix()}')
    for model in (User, AppSetting, FeatureAccessPolicy):
        model.__table__.create(engine)

    def set_access(user_id, decision):
        with Session(engine) as session:
            save_feature_access_policy_overrides(session, subject_type='user', subject_user_id=user_id,
                                                 overrides={'note-tools': 'allow', 'notes.preparation': decision})

    users = []
    with Session(engine) as session:
        for username in ('preparation-first', 'preparation-other'):
            user = User(username=username, hashed_password='unused', is_active=True)
            session.add(user)
            session.flush()
            users.append((user.id, {'Authorization': f'Bearer {auth.create_user_access_token(user)}'}))
        session.commit()
    for user_id, _ in users:
        set_access(user_id, 'allow')
    (owner, first), (_, other) = users
    store = PreparationStore(owner)
    sources = [{'id': key, 'hash': key, 'text': key} for key in ('changed', 'same', '__proto__')]
    old = store.cache_snapshot(sources, {'complete': True})
    change = store.save_packet(old['id'], PreparationPacket(title='追踪变化', intent='测试', evidence_ids=['changed']))
    stable = store.save_packet(old['id'], PreparationPacket(title='保持', intent='测试', evidence_ids=['same']))
    removed = store.save_packet(old['id'], PreparationPacket(title='被移除的证据', intent='测试', evidence_ids=['__proto__']))
    store.record_run({'status': 'done'})

    def sessions():
        with Session(engine) as session:
            yield session

    app = FastAPI()
    app.include_router(preparation_api.router, prefix=PREPARATION_OVERVIEW_URL)
    app.dependency_overrides[auth.get_session] = sessions
    revision, _ = release_content(candidate.ROOT)
    node = candidate.node_script_command(candidate.ROOT / candidate.SERVER_FILE)[0]
    with serve(app) as upstream:
        with socket.socket() as address:
            address.bind(('127.0.0.1', 0))
            port = address.getsockname()[1]
        release = candidate.SlotRelease(revision, node, {}, python_port=upstream, default_api=True)
        worker = candidate.start_worker(release, candidate.ROOT, port)
        try:
            def compare(path, headers, status=200, *, native=True):
                baseline = http(upstream, 'GET', path, headers=headers)
                actual = http(port, 'GET', path, headers=headers)
                assert actual[0] == baseline[0] == status
                assert actual[1].get('X-CodeYun-Preparation-View') == ('typescript' if native else None)
                assert actual[1].get('WWW-Authenticate') == baseline[1].get('WWW-Authenticate')
                assert json.loads(actual[2]) == json.loads(baseline[2])
                return json.loads(actual[2])

            path = PREPARATION_OVERVIEW_URL
            evidence = f'{path}/snapshots/{old["id"]}'
            query = evidence + '?evidence_ids=__proto__&evidence_ids=changed&evidence_ids=changed'
            compare(path, {}, 401, native=False)
            compare(query, {}, 401, native=False)
            assert compare(path, other)['packets'] == []
            compare(query, other, 404, native=False)
            assert len(compare(evidence, first, native=False)['sources']) == 3
            assert [item['id'] for item in compare(query, first)['sources']] == ['changed', '__proto__']
            assert compare(evidence + '?evidence_ids=missing', first)['sources'] == []
            assert not any(item['stale'] for item in compare(path, first)['packets'])

            store.cache_snapshot([{**sources[0], 'hash': 'updated'}, sources[1]], {'complete': False})
            body = compare(path, first)
            assert body['snapshot']['sources'] == [] and body['snapshot']['source_count'] == 2
            assert body['runs'][0]['status'] == 'done'
            assert {item['id']: item['stale'] for item in body['packets']} == {
                change['id']: True, stable['id']: False, removed['id']: True,
            }
            reviewed = http(port, 'PATCH', f'{path}/packets/{change["id"]}',
                            headers={**first, 'Content-Type': 'application/json'}, body='{"decision":"deferred"}')
            assert reviewed[0] == 200 and reviewed[1].get('X-CodeYun-Preparation-View') is None
            assert next(item for item in compare(path, first)['packets'] if item['id'] == change['id'])['decision'] == 'deferred'
            with monkeypatch.context() as scope:
                scope.setattr(preparation_api, 'PREPARATION_VIEW_MAX_BYTES', 1)
                compare(path, first, native=False)
                compare(query, first, native=False)
            with monkeypatch.context() as scope:
                scope.setattr(preparation_api, 'PreparationStore', lambda _: SimpleNamespace(overview=store.overview))
                compare(path, first, native=False)
            store.record_run({'status': 'legacy', 'revision': 2**53 + 1})
            assert compare(path, first, native=False)['runs'][-1]['revision'] == 2**53 + 1
            set_access(owner, 'deny')
            compare(path, first, 403, native=False)
            compare(query, first, 403, native=False)
        finally:
            candidate.stop_worker(worker)
            engine.dispose()


def test_node_job_export_matches_python_csv_and_checks_current_owner(monkeypatch, tmp_path):
    from backend.plugins.modules import job_intel
    from backend.plugins.modules.job_intel import api as job_api, paths, storage

    monkeypatch.setattr(auth, 'SECRET_KEY', secrets.token_hex(32))
    monkeypatch.setattr(paths, 'data_root', lambda: tmp_path)
    engine = create_engine(f'sqlite:///{(tmp_path / "users.sqlite").as_posix()}')
    User.__table__.create(engine)
    with Session(engine) as session:
        owner = User(username='job-owner', hashed_password='unused', is_active=True, is_superuser=True)
        user = User(username='job-reader', hashed_password='unused', is_active=True)
        session.add_all([owner, user])
        session.flush()
        owner_id = owner.id
        owner_headers = {'Authorization': f'Bearer {auth.create_user_access_token(owner)}'}
        user_headers = {'Authorization': f'Bearer {auth.create_user_access_token(user)}'}
        session.commit()
    with storage.connect() as connection:
        for index, title in enumerate(('ignored listing', 'SQL, "分析"\r\n职位', '=SQL公式'), 1):
            storage.upsert_job(connection, {
                'url': f'https://www.liepin.com/job/{index}.shtml', 'title': title,
                'company': '示例公司', 'salary_text': '20-30k', 'location': '广州',
            }, kind='list', source_id='fixture', run_id=1, now=1700000000 + index)
    jobs = storage.list_jobs(sort='last_seen')['items']
    storage.update_job_flags(jobs[0]['id'], starred=True, note='@示例')
    storage.update_job_flags(jobs[1]['id'], note='很长的备注' * 92)
    storage.update_job_flags(jobs[2]['id'], ignored=True)

    def sessions():
        with Session(engine) as session:
            yield session

    app = FastAPI()
    job_intel.register(app)
    app.dependency_overrides[auth.get_session] = sessions
    revision, _ = release_content(candidate.ROOT)
    node = candidate.node_script_command(candidate.ROOT / candidate.SERVER_FILE)[0]
    with serve(app) as upstream:
        with socket.socket() as address:
            address.bind(('127.0.0.1', 0))
            port = address.getsockname()[1]
        release = candidate.SlotRelease(revision, node, {}, python_port=upstream, default_api=True)
        worker = candidate.start_worker(release, candidate.ROOT, port)
        try:
            def compare(query='', headers=owner_headers, status=200, *, native=True):
                path = JOB_EXPORT_URL + query
                baseline = http(upstream, 'GET', path, headers=headers)
                actual = http(port, 'GET', path, headers=headers)
                assert actual[0] == baseline[0] == status
                assert actual[2] == baseline[2]
                for name in ('Content-Type', 'Content-Length', 'X-Export-Total', 'X-Export-Count', 'X-Export-Truncated',
                             'X-Export-Limit', 'Access-Control-Expose-Headers', 'WWW-Authenticate'):
                    assert actual[1].get(name) == baseline[1].get(name)
                if status == 200:
                    assert re.fullmatch(r'attachment; filename="job-intel-\d{8}-\d{6}\.csv"', actual[1]['Content-Disposition'])
                assert actual[1].get('X-CodeYun-Job-Export') == ('typescript' if native else None)
                return actual[1], actual[2]

            compare(headers={}, status=401, native=False)
            compare(headers=user_headers, status=400, native=False)
            compare('?ignored=invalid', status=422, native=False)
            export_headers, csv_bytes = compare('?q=SQL&sort=last_seen')
            assert export_headers['X-Export-Count'] == '2'
            assert csv_bytes.startswith(b'\xef\xbb\xbfid,')
            content = csv_bytes.decode('utf-8-sig')
            assert "'=SQL公式" in content and '"SQL, ""分析""\r\n职位"' in content
            assert "'@示例" in content and '2023-11-15T06:13:23+08:00' in content
            assert compare('?' + urlencode({'q': '不存在'}))[0]['X-Export-Count'] == '0'
            assert compare('?starred=true')[0]['X-Export-Count'] == '1'
            assert compare('?ignored=only')[0]['X-Export-Count'] == '1'
            host_headers = {**owner_headers, 'Host': 'codeyun.example', 'Accept': job_api.JOB_EXPORT_MEDIA_TYPE}
            ordinary = http(upstream, 'GET', JOB_EXPORT_URL + '?q=SQL&sort=last_seen', headers=host_headers)
            assert ordinary[1]['Content-Type'] == 'text/csv; charset=utf-8' and ordinary[2] == csv_bytes

            full_query = '?ignored=all&sort=last_seen'
            with monkeypatch.context() as scope:
                scope.setattr(job_api, 'EXPORT_MAX_ROWS', 2)
                truncated_headers, truncated_csv = compare(full_query)
                assert truncated_headers['X-Export-Truncated'] == '1'
                assert '# 已截断：共 3 条' in truncated_csv.decode('utf-8-sig')
            with monkeypatch.context() as scope:
                scope.setattr(job_api, 'JOB_EXPORT_MAX_SNAPSHOT_BYTES', 960)
                assert compare('?starred=true')[0]['X-Export-Count'] == '1'
                compare(full_query, native=False)
            with monkeypatch.context() as scope:
                scope.setattr(job_api, 'JOB_EXPORT_MEDIA_TYPE', 'application/x-legacy-fixture')
                compare(native=False)
            with Session(engine) as session:
                user = session.get(User, owner_id)
                user.is_superuser = False
                session.add(user)
                session.commit()
            compare(status=400, native=False)
        finally:
            candidate.stop_worker(worker)
            engine.dispose()


def test_skill_book_reading_preserves_reader_anchor_and_shelf_permissions(monkeypatch, tmp_path):
    from backend.core.library.skill_book_access import ensure_local_skill_book_asset

    monkeypatch.setattr(auth, 'SECRET_KEY', secrets.token_hex(32))
    monkeypatch.setenv('CODEYUN_SKILLS_ROOT', str(tmp_path))
    skill = tmp_path / 'example'
    skill.mkdir()
    source = skill / 'SKILL.md'
    source.write_text('阅' * 1000, encoding='utf-8')
    engine = create_engine(f'sqlite:///{(tmp_path / "skills.sqlite").as_posix()}')
    for model in (User, LibraryBookAsset, LibraryBookPlacement, LibraryReadingState, ResourceIdentity,
                  PdfLibraryBookshelf, PdfBookshelfPlacement, ResourceAccessGrant):
        model.__table__.create(engine)
    with Session(engine) as session:
        owner = User(username='code4101', hashed_password='unused', is_active=True)
        reader = User(username='skill-reader', hashed_password='unused', is_active=True)
        session.add_all([owner, reader])
        session.commit()
        asset, _, shelf, _ = ensure_local_skill_book_asset(session)
        shelf.logical_page_target_characters = 500
        asset.metadata_json = {'page_format': 'A5'}
        shelf_id = shelf.id
        owner_headers = {'Authorization': f'Bearer {auth.create_user_access_token(owner)}'}
        reader_headers = {'Authorization': f'Bearer {auth.create_user_access_token(reader)}'}
        grant = ResourceAccessGrant(resource_type=pdf_api.LIBRARY_BOOKSHELF_RESOURCE_TYPE,
                                    resource_id=shelf_id, subject_key=f'user:{reader.id}', subject_type='user',
                                    subject_user_id=reader.id, role='viewer', updated_by_user_id=owner.id)
        session.add_all([asset, shelf, grant])
        session.flush()
        grant_id = grant.id
        session.commit()

    def sessions():
        with Session(engine) as session:
            yield session

    app = FastAPI()
    app.include_router(skill_books_api.router, prefix='/api/skill-books')
    app.dependency_overrides[auth.get_session] = sessions
    revision, _ = release_content(candidate.ROOT)
    node = candidate.node_script_command(candidate.ROOT / candidate.SERVER_FILE)[0]
    with serve(app) as upstream:
        with socket.socket() as address:
            address.bind(('127.0.0.1', 0))
            port = address.getsockname()[1]
        release = candidate.SlotRelease(revision, node, {}, python_port=upstream, default_api=True)
        worker = candidate.start_worker(release, candidate.ROOT, port)
        try:
            def compare(headers, status=200, *, native=True):
                baseline = http(upstream, 'GET', SKILL_BOOK_READING_URL, headers=headers)
                actual = http(port, 'GET', SKILL_BOOK_READING_URL, headers=headers)
                assert actual[0] == baseline[0] == status
                for name in ('WWW-Authenticate', 'Content-Type', 'Cache-Control', 'Pragma'):
                    assert actual[1].get(name) == baseline[1].get(name)
                assert actual[1].get('X-CodeYun-Skill-Book-Reading') == ('typescript' if native else None)
                assert json.loads(actual[2]) == json.loads(baseline[2])
                return json.loads(actual[2])

            compare({}, 401, native=False)
            before = compare(reader_headers)
            assert before['current_page'] == 1 and before['page_format'] == 'A5'
            catalog_status, _, catalog = http(upstream, 'GET', f'/api/skill-books/local/catalog?bookshelf_id={shelf_id}',
                                              headers=reader_headers)
            assert catalog_status == 200
            chapter_id = json.loads(catalog)['skills'][0]['chapters'][0]['id']
            payload = json.dumps({'chapter_id': chapter_id, 'character_offset': 1000, 'chapter_revision': 'saved'}).encode()
            headers = {**reader_headers, 'Content-Type': 'application/json'}
            saved_status, saved_headers, saved_body = http(port, 'PUT', SKILL_BOOK_READING_URL, headers=headers, body=payload)
            assert saved_status == 200 and 'X-CodeYun-Skill-Book-Reading' not in saved_headers
            current = compare(reader_headers)
            assert current == json.loads(saved_body)
            assert current['character_offset'] == 1000 and current['current_page'] == 2
            assert compare(owner_headers) == before
            ordinary = http(upstream, 'GET', SKILL_BOOK_READING_URL, headers={
                **reader_headers, 'Host': 'codeyun.example', 'Accept': skill_books_api.SKILL_BOOK_READING_MEDIA_TYPE,
            })
            assert ordinary[1]['Content-Type'] == 'application/json'
            assert json.loads(ordinary[2]) == current

            source.write_text('阅' * 499, encoding='utf-8')
            shortened = compare(reader_headers)
            assert shortened['character_offset'] == 499 and shortened['current_page'] == 1
            assert shortened['chapter_revision'] == 'saved'
            with monkeypatch.context() as oversized:
                oversized.setattr(skill_books_api, 'SKILL_BOOK_READING_MAX_BYTES', 1)
                assert compare(reader_headers, native=False) == shortened
            with monkeypatch.context() as older_core:
                older_core.delattr(skill_books_api.management, 'get_local_skill_book_reading_inputs')
                older_core.setattr(skill_books_api.management, 'get_local_skill_book_reading_state',
                                   lambda *_: skill_books_api.SkillBookReadingStatePayload(**shortened))
                assert compare(reader_headers, native=False) == shortened

            with Session(engine) as session:
                session.delete(session.get(ResourceAccessGrant, grant_id))
                session.commit()
            compare(reader_headers, 404, native=False)
            assert compare(owner_headers) == before
        finally:
            candidate.stop_worker(worker)
            engine.dispose()


def test_ebook_views_and_resources_check_current_owner(monkeypatch, tmp_path):
    monkeypatch.setattr(auth, 'SECRET_KEY', secrets.token_hex(32))
    monkeypatch.setattr(library_storage, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path / 'data'))
    engine = create_engine(f'sqlite:///{(tmp_path / "ebooks.sqlite").as_posix()}')
    for model in (User, LibraryBookAsset, LibraryBookPlacement, LibraryReadingState):
        model.__table__.create(engine)
    book_id = 'ebook:gateway'
    with Session(engine) as session:
        owner = User(username='ebook-owner', hashed_password='unused', is_active=True)
        other = User(username='ebook-other', hashed_password='unused', is_active=True, is_superuser=True)
        session.add_all([owner, other])
        session.flush()
        owner_id = owner.id
        owner_headers = {'Authorization': f'Bearer {auth.create_user_access_token(owner)}'}
        other_headers = {'Authorization': f'Bearer {auth.create_user_access_token(other)}'}
        for identity, topic, kind, fmt, shelf in (
            (book_id, 12, 'ebook', 'epub', 'shelf-a'),
            ('source', 13, 'ebook', 'markdown', 'shelf-a'),
            ('draft', 14, 'article-collection', 'html', 'shelf-b'),
        ):
            session.add(LibraryBookAsset(id=identity, title=identity, resource_type=ebooks_api.BOOK_RESOURCE_TYPE,
                                         owner_user_id=owner_id, source_kind=f'fixture:{topic}',
                                         metadata_json={'topic_id': topic, 'book_kind': kind, 'format': fmt}))
            session.add(LibraryBookPlacement(book_asset_id=identity, user_id=owner_id, bookshelf_id=shelf, shelf_index=2))
        session.add(LibraryReadingState(resource_type=ebooks_api.BOOK_RESOURCE_TYPE, resource_id=book_id,
                                        user_id=owner_id, chapter_id='start', state_json={'current_page': 2, 'page_count': 4}))
        session.commit()

    resource = library_storage.library_book_path(owner_id, 12).parent / 'resources' / '插图.png'
    resource.parent.mkdir(parents=True)
    original = b'ebook-fixture-image'
    resource.write_bytes(original)
    document = library_storage.library_book_path(owner_id, 12)
    document.write_text(json.dumps({
        'topic_id': 12, 'title': '文档标题', 'author': '', 'source_url': '',
        'content_html': '<article id="start">正文</article>', 'content_markdown': '正文',
        'toc': [{'title': '开篇', 'anchor': 'start', 'number': '1', 'level': 1}],
        'revision': 'rev-1', 'post_count': 1, 'selected_reply_count': 0, 'imported_at': 100.0,
    }, ensure_ascii=False), encoding='utf-8')
    font = resource.with_name('font.woff2')
    font.write_bytes(b'ebook-fixture-font')
    path = '/api/linux-do-books/' + quote(book_id, safe='') + '/resources/' + quote(resource.name)
    marker = 'X-CodeYun-Ebook-Resource'
    supports_snapshot = True

    def sessions():
        with Session(engine) as session:
            yield session

    app = FastAPI()
    app.include_router(ebooks_api.router, prefix='/api/linux-do-books')
    app.dependency_overrides[auth.get_session] = sessions

    @app.middleware('http')
    async def legacy_listener(request, call_next):
        if not supports_snapshot and request.headers.get('accept') in (
            ebooks_api.EBOOK_RESOURCE_MEDIA_TYPE, ebooks_api.EBOOK_LIST_MEDIA_TYPE, ebooks_api.EBOOK_DETAIL_MEDIA_TYPE,
        ):
            request.scope['headers'] = [(key, value) for key, value in request.scope['headers'] if key != b'accept']
            request = Request(request.scope, request.receive)
        return await call_next(request)

    revision, _ = release_content(candidate.ROOT)
    node = candidate.node_script_command(candidate.ROOT / candidate.SERVER_FILE)[0]
    with serve(app) as upstream:
        release = candidate.SlotRelease(revision, node, {}, python_port=upstream, default_api=True,
                                        ebook_resource_root=str(library_storage.library_books_root()))
        with socket.socket() as address:
            address.bind(('127.0.0.1', 0))
            port = address.getsockname()[1]
        worker = candidate.start_worker(release, candidate.ROOT, port)
        try:
            def compare(headers, status, *, native=False, url=path, native_marker=marker, expect_json=False):
                baseline = http(upstream, 'GET', url, headers=headers)
                actual = http(port, 'GET', url, headers=headers)
                assert actual[0] == baseline[0] == status
                assert actual[1].get(native_marker) == ('typescript' if native else None)
                for header in ('WWW-Authenticate', 'Content-Type', 'Content-Range', 'ETag', 'Last-Modified'):
                    assert actual[1].get(header) == baseline[1].get(header)
                if expect_json:
                    assert json.loads(actual[2]) == json.loads(baseline[2])
                    return json.loads(actual[2])
                assert actual[2] == baseline[2]
                return actual[2]

            def book_view(url, headers, status=200, *, native=True):
                return compare(headers, status, native=native, url=url, native_marker='X-CodeYun-Ebook-View',
                               expect_json=True)

            detail_url = EBOOK_LIST_URL + '/' + quote(book_id, safe='')
            book_view(EBOOK_LIST_URL, {}, 401, native=False)
            assert book_view(EBOOK_LIST_URL, other_headers) == []
            book_view(detail_url, other_headers, 404, native=False)
            listed = {book['id']: book for book in book_view(EBOOK_LIST_URL, owner_headers)}
            assert set(listed) == {book_id, 'source', 'draft'}
            assert listed[book_id]['reading_state']['current_page'] == 2
            assert [listed[entry]['capabilities']['edit_mode'] for entry in (book_id, 'source', 'draft')] == [None, 'source', 'html']
            assert len(book_view(EBOOK_LIST_URL + '?bookshelf_id=shelf-a', owner_headers)) == 2
            detail = book_view(detail_url, owner_headers)
            assert detail['toc'][0]['anchor'] == 'start' and detail['content_markdown'] == '正文'
            assert detail['bookshelf_placement']['shelf_index'] == 2
            with monkeypatch.context() as oversized:
                oversized.setattr(ebooks_api, 'EBOOK_VIEW_MAX_BYTES', 1)
                book_view(detail_url, owner_headers, native=False)

            compare({}, 401)
            compare({'Authorization': 'Bearer invalid'}, 401)
            compare(other_headers, 404)
            assert compare(owner_headers, 200, native=True) == original
            assert compare({**owner_headers, 'Range': 'bytes=2-6'}, 206, native=True) == original[2:7]
            assert compare({**owner_headers, 'Range': 'bytes=-4'}, 206) == original[-4:]
            assert compare(owner_headers, 200, native=True, url=path.rsplit('/', 1)[0] + '/font.woff2') == b'ebook-fixture-font'
            compare(owner_headers, 404, url=path.rsplit('/', 1)[0] + '/absent.png')
            private_headers = {**owner_headers, 'Accept': ebooks_api.EBOOK_RESOURCE_MEDIA_TYPE}
            assert http(upstream, 'GET', path, headers=private_headers)[1].get_content_type() == ebooks_api.EBOOK_RESOURCE_MEDIA_TYPE
            assert compare({**private_headers, 'Host': 'codeyun.test', 'X-Forwarded-Proto': 'https'}, 200, native=True) == original

            supports_snapshot = False
            assert compare(owner_headers, 200) == original
            book_view(EBOOK_LIST_URL, owner_headers, native=False)
            supports_snapshot = True
            resource.write_bytes(b'replacement')
            assert compare(owner_headers, 200, native=True) == b'replacement'
            with Session(engine) as session:
                session.get(User, owner_id).is_active = False
                session.commit()
            compare(owner_headers, 400)
        finally:
            candidate.stop_worker(worker)
            engine.dispose()


def test_tcg_catalog_node_matches_provider_and_legacy_views(monkeypatch, tmp_path):
    monkeypatch.setattr(tcg_api, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path / 'data'))
    engine = create_engine(f'sqlite:///{(tmp_path / "tcg.sqlite").as_posix()}')
    PokemonTcgCardRecord.__table__.create(engine)
    root = tmp_path / 'data' / 'pokemon_tcg' / tcg_api.DATASET_ID
    root.mkdir(parents=True)
    raw_cards = root / 'raw_cards.json'
    images = root / 'images'
    image = images / 'fixture' / '示例.png'
    image.parent.mkdir(parents=True)
    initial_bytes = b'tcg-image-fixture-contents'
    image.write_bytes(initial_bytes)

    def write_cards(cards):
        candidate_file = raw_cards.with_suffix('.tmp')
        candidate_file.write_text(json.dumps(cards, ensure_ascii=False), encoding='utf-8')
        candidate_file.replace(raw_cards)

    def card(slug, number, *, set_slug='fixture', color='{ G }'):
        return {'set_slug': set_slug, 'source_card_slug': slug, 'official_number': number,
                'official_name': 'FiXture', 'color': color, 'zh': {'name': '测试'}}

    cards = [card('ten', '10'), card('two', '２'), card('missing', '', color=''),
             card('other', '1', set_slug='__proto__', color='__proto__')]
    write_cards([*cards, None])

    def sessions():
        with Session(engine) as session:
            yield session

    app = FastAPI()
    app.include_router(tcg_api.router, prefix='/api/pokemon-tcg')
    app.dependency_overrides[tcg_api.get_session] = sessions
    supports_snapshot = True

    @app.middleware('http')
    async def previous_backend(request, call_next):
        if not supports_snapshot and request.headers.get('accept') in (
            tcg_api.TCG_META_MEDIA_TYPE, tcg_api.TCG_CARDS_MEDIA_TYPE, tcg_api.TCG_IMAGE_MEDIA_TYPE,
        ):
            request.scope['headers'] = [(key, value) for key, value in request.scope['headers'] if key != b'accept']
            request = Request(request.scope, request.receive)
        return await call_next(request)

    revision, _ = release_content(candidate.ROOT)
    node = candidate.node_script_command(candidate.ROOT / candidate.SERVER_FILE)[0]
    with serve(app) as upstream:
        release = candidate.SlotRelease(revision, node, {}, python_port=upstream, default_api=True,
                                        tcg_image_root=str(images))
        with socket.socket() as address:
            address.bind(('127.0.0.1', 0))
            port = address.getsockname()[1]
        worker = candidate.start_worker(release, candidate.ROOT, port)
        try:
            def compare(path, *, status=200, projected=True, headers=None):
                expected = http(upstream, 'GET', path, headers=headers or {})
                actual = http(port, 'GET', path, headers=headers or {})
                assert actual[0] == expected[0] == status
                assert json.loads(actual[2]) == json.loads(expected[2])
                assert actual[1].get(TCG_CATALOG_HEADER) == ('typescript' if projected else None)
                assert actual[1].get('Cache-Control') == expected[1].get('Cache-Control')
                assert actual[1].get_content_type() == 'application/json'
                return json.loads(actual[2])

            meta = compare(TCG_META_URL)
            assert meta['storage'] == 'snapshot' and meta['card_count'] == 4
            assert meta['set_counts']['__proto__'] == 1
            assert meta['type_counts']['none']['label'] == '无属性'
            query = urlencode({'q': ' 测试 ', 'set': 'fixture', 'type': '{ G }', 'page_size': 1})
            result = compare(f'{TCG_CARDS_URL}?{query}')
            assert result['total'] == 2 and result['items'][0]['source_card_slug'] == 'two'
            assert compare(f'{TCG_CARDS_URL}?{query}&page=2')['items'][0]['source_card_slug'] == 'ten'
            assert compare(f'{TCG_CARDS_URL}?type=none&q=FIXTURE')['total'] == 1
            assert not compare(f'{TCG_CARDS_URL}?page=100')['items']
            compare(f'{TCG_CARDS_URL}?page_size=241', status=422, projected=False)
            assert compare(f'{TCG_CARDS_URL}?page={2**53 + 1}', projected=False)['page'] == 2**53 + 1

            private = {'Accept': tcg_api.TCG_META_MEDIA_TYPE}
            assert http(upstream, 'GET', TCG_META_URL, headers=private)[1].get_content_type() == tcg_api.TCG_META_MEDIA_TYPE
            compare(TCG_META_URL, headers={**private, 'Host': 'codeyun.test', 'X-Forwarded-Proto': 'https'})
            supports_snapshot = False
            compare(TCG_META_URL, projected=False)
            supports_snapshot = True

            old_file = raw_cards.stat()
            write_cards([cards[0], {**cards[1], 'zh': {'name': '更新'}}, *cards[2:], None])
            assert raw_cards.stat().st_size == old_file.st_size
            os.utime(raw_cards, ns=(old_file.st_atime_ns, old_file.st_mtime_ns))
            assert raw_cards.stat().st_mtime_ns == old_file.st_mtime_ns
            assert compare(f'{TCG_CARDS_URL}?{urlencode({"q": "更新"})}')['total'] == 1

            write_cards([*cards, card('legacy-large', str(2**53 + 1))])
            assert compare(TCG_META_URL)['card_count'] == 5
            assert compare(TCG_CARDS_URL, projected=False)['total'] == 5
            with Session(engine) as session:
                session.add(PokemonTcgCardRecord(dataset_id=tcg_api.DATASET_ID, source_card_slug='translated',
                                                 raw_json=card('translated', '1'),
                                                 zh_json={'translation_version': 'v2', 'name': '新译本'}))
                session.commit()
            assert compare(TCG_META_URL)['translation'] == {'available': True, 'version': 'v2'}
            result = compare(f'{TCG_CARDS_URL}?{urlencode({"q": "新译本"})}')
            assert result['total'] == 1 and result['items'][0]['_storage'] == 'database'
            with Session(engine) as session:
                record = session.exec(select(PokemonTcgCardRecord)).one()
                updated_at = record.updated_at
                record.zh_json = {'translation_version': 'v2', 'name': '新版本'}
                session.add(record)
                session.commit()
                assert record.updated_at == updated_at
            assert compare(f'{TCG_CARDS_URL}?{urlencode({"q": "新译本"})}')['total'] == 0
            assert compare(f'{TCG_CARDS_URL}?{urlencode({"q": "新版本"})}')['total'] == 1

            image_url = TCG_IMAGE_PREFIX + 'fixture/' + quote(image.name)
            private_image = {'Accept': tcg_api.TCG_IMAGE_MEDIA_TYPE}
            metadata = http(upstream, 'GET', image_url, headers=private_image)
            assert metadata[1].get_content_type() == tcg_api.TCG_IMAGE_MEDIA_TYPE
            assert json.loads(metadata[2])['path'] == 'fixture/示例.png'
            for request_headers, expected_bytes, status, native in (
                ({}, initial_bytes, 200, True),
                ({'Range': 'bytes=2-6'}, initial_bytes[2:7], 206, True),
                ({'Range': 'bytes=-4'}, initial_bytes[-4:], 206, False),
                ({'Range': 'bytes=2-6', 'If-Range': '"old"'}, initial_bytes, 200, True),
                ({**private_image, 'Host': 'codeyun.test', 'X-Forwarded-Proto': 'https'}, initial_bytes, 200, True),
            ):
                baseline = http(upstream, 'GET', image_url, headers=request_headers)
                actual = http(port, 'GET', image_url, headers=request_headers)
                assert actual[0] == baseline[0] == status and actual[2] == baseline[2] == expected_bytes
                assert actual[1].get(TCG_IMAGE_HEADER) == ('typescript' if native else None)
                for key in ('Content-Type', 'ETag', 'Last-Modified', 'Content-Range', 'Content-Disposition'):
                    assert actual[1].get(key) == baseline[1].get(key)
            assert http(port, 'HEAD', image_url)[0] == http(upstream, 'HEAD', image_url)[0] == 405
            assert http(port, 'GET', TCG_IMAGE_PREFIX + 'missing.png')[0] == 404
            image.write_bytes(b'updated fixture')
            assert http(port, 'GET', image_url)[2] == b'updated fixture'
            supports_snapshot = False
            legacy_image = http(port, 'GET', image_url, headers=private_image)
            assert legacy_image[2] == b'updated fixture' and TCG_IMAGE_HEADER not in legacy_image[1]
        finally:
            candidate.stop_worker(worker)
            engine.dispose()


def test_furnace_reads_match_python_and_reload_the_catalog(monkeypatch, tmp_path):
    monkeypatch.setenv('ZAOHUA_REVERSE_ROOT', str(tmp_path))
    path = get_zaohua_catalog_path()
    path.parent.mkdir(parents=True)
    catalog = {'schema_version': 1, 'source': {'steam_build_id': 'fixture'}, 'furnaces': [
        {'item_id': 202, 'grade_id': 302, 'grade_name': '一阶中品', 'display_order': 3, 'element_key': 'fire',
         'element_name': '火', 'search_text': '火炉 fire', 'icon_path': r' furnace\fire '},
        {'item_id': 201, 'grade_id': 302, 'grade_name': '一阶中品', 'display_order': 1, 'element_key': 'fire',
         'element_name': '火', 'search_text': '火炉 fire'},
        {'item_id': 300, 'grade_id': 499, 'grade_name': '未知', 'display_order': 2, 'search_text': 'earth'},
    ]}
    path.write_text(json.dumps(catalog), encoding='utf-8')
    app = FastAPI()
    app.include_router(zaohua_router, prefix='/api/zaohua')
    version, _ = release_content(candidate.ROOT)
    node = candidate.node_script_command(candidate.ROOT / candidate.SERVER_FILE)[0]
    base = ZAOHUA_FURNACES_URL

    with serve(app) as upstream, socket.socket() as address:
        address.bind(('127.0.0.1', 0))
        port = address.getsockname()[1]
        address.close()
        release = candidate.SlotRelease(version, node, {}, python_port=upstream, default_api=True,
                                        zaohua_furnaces={'path': str(path)})
        process = candidate.start_worker(release, candidate.ROOT, port)
        try:
            def compare(method, route, native=True):
                expected_status, expected_headers, expected = http(upstream, method, route)
                status, headers, actual = http(port, method, route)
                assert status == expected_status, route
                assert headers.get('Allow') == expected_headers.get('Allow'), route
                assert headers.get(ZAOHUA_FURNACES_HEADER) == ('typescript' if native else None), route
                if method == 'HEAD':
                    assert actual == expected == b''
                else:
                    assert json.loads(actual) == json.loads(expected), route
                return status, json.loads(actual) if actual else None

            for target in (f'{base}/meta', base, f'{base}/201', f'{base}/9999', f'{base}/invalid',
                           f'{base}?sort_by=grade&sort_order=desc&page_size=2', f'{base}?element=fire&q=+FIRE+',
                           f'{base}?page=4&page=2&page_size=1', f'{base}?sort_by=x&sort_order=x&page=0&page_size=201'):
                status, body = compare('GET', target)
                candidate.verify_http(port, version, {target: HttpProbe(body, status, native_header=ZAOHUA_FURNACES_HEADER)})
            compare('HEAD', f'{base}/meta')
            compare('POST', base)
            compare('GET', f'{base}?page=9007199254740993', native=False)
            with pytest.raises(RuntimeError, match='Node Web verification failed'):
                fallback = f'{base}?page=9007199254740993'
                _status, _headers, body = http(upstream, 'GET', fallback)
                candidate.verify_http(port, version, {fallback: HttpProbe(json.loads(body), native_header=ZAOHUA_FURNACES_HEADER)})

            catalog['furnaces'].pop()
            path.write_text(json.dumps(catalog), encoding='utf-8')
            assert compare('GET', f'{base}/meta')[1]['furnace_count'] == 2
            path.write_text('{invalid json', encoding='utf-8')
            assert compare('GET', f'{base}/meta', native=False)[0] == 500
        finally:
            candidate.stop_worker(process)


@pytest.mark.parametrize('default_api', [False, True])
def test_gateway_retains_python_permissions_and_relays_live_events(monkeypatch, default_api):
    monkeypatch.setattr(auth, 'SECRET_KEY', secrets.token_hex(32))
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    AppSetting.__table__.create(engine)
    FeatureAccessPolicy.__table__.create(engine)
    User.__table__.create(engine)
    with Session(engine) as session:
        user = User(username='gateway-fixture', email='gateway@example.test', hashed_password='unused', is_active=True)
        session.add(user)
        session.commit()
        token = auth.create_user_access_token(user)

    app = FastAPI()
    app.include_router(access_api.router, prefix='/api/access')

    def session_dependency():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[access_api.get_session] = session_dependency
    app.add_api_websocket_route('/api/fixture/events', access_api.access_context_events)

    @app.get('/api/auth/me')
    def profile(user: User = Depends(auth.get_current_active_user)):
        return {'username': user.username}

    @app.get('/api/fixture/identity/')
    def identity(request: Request):
        return {'scheme': request.url.scheme, 'client': request.client.host, 'host': request.url.hostname}

    @app.post('/api/fixture/stream')
    @app.post(ACCESS_REVISION_URL)
    async def stream_fixture(request: Request):
        assert request.scope['query_string'] == b'key=%2F&key=two'
        assert request.headers['authorization'] == f'Bearer {token}'
        assert request.headers['range'] == 'bytes=1-4'
        assert {'x-forwarded-for', 'x-real-ip', 'forwarded', 'x-hop'}.isdisjoint(request.headers)
        await broadcast_feature_access_revision('fixture-changed')
        body = await request.body()
        response = StreamingResponse(iter((body[:2], body[2:])), status_code=206,
                                     headers={'Content-Range': 'bytes 1-4/5'})
        response.set_cookie('first', 'one')
        response.set_cookie('second', 'two')
        return response

    version, _ = release_content(candidate.ROOT)
    node = candidate.node_script_command(candidate.ROOT / candidate.SERVER_FILE)[0]
    process = None
    try:
        with serve(app) as upstream:
            release = candidate.SlotRelease(version, node, {}, python_port=upstream, default_api=default_api)
            with socket.socket() as address:
                address.bind(('127.0.0.1', 0))
                port = address.getsockname()[1]
            process = candidate.start_worker(release, candidate.ROOT, port, preflight=True)
            check_gateway(port, upstream, token, default_api)
            events = '/api/fixture/events' if default_api else ACCESS_EVENTS_URL
            with connect(f'ws://127.0.0.1:{port}{events}', subprotocols=[token], open_timeout=4) as ws:
                assert json.loads(ws.recv(timeout=4))['type'] == 'access-context-revision'
                assert process.stdin is not None
                process.stdin.close()
                assert process.wait(timeout=3) == 0
                with pytest.raises(ConnectionClosed):
                    ws.recv(timeout=4)
            candidate.stop_worker(process)
            process = candidate.start_worker(release, candidate.ROOT, port, preflight=True)
        assert http(port, 'GET', ACCESS_REVISION_URL)[0] == 502
        assert http(port, 'GET', GUIDE_URL)[0] == 200
    finally:
        if process is not None:
            candidate.stop_worker(process)
        engine.dispose()


def check_gateway(port, upstream, token, default_api):
    headers = {'Authorization': f'Bearer {token}'}
    for access_headers, subject in (({}, 'anonymous'), (headers, 'user')):
        original_context = http(upstream, 'GET', ACCESS_CONTEXT_URL, headers=access_headers)
        relayed_context = http(port, 'GET', ACCESS_CONTEXT_URL, headers=access_headers)
        assert relayed_context[0] == original_context[0] == 200
        assert relayed_context[2] == original_context[2]
        assert relayed_context[1]['Cache-Control'] == 'private, no-store'
        assert json.loads(relayed_context[2])['subject']['kind'] == subject
    original = http(upstream, 'GET', ACCESS_REVISION_URL, headers=headers)
    actual = http(port, 'GET', ACCESS_REVISION_URL, headers=headers)
    assert actual[0] == original[0] == 200
    assert actual[2] == original[2]
    assert actual[1]['Cache-Control'] == 'private, no-store'
    assert actual[1]['X-CodeYun-Web-Runtime'] == 'nodejs'
    assert http(port, 'GET', '/api/unmigrated')[0] == 404
    assert http(port, 'GET', GUIDE_URL)[0] == 200
    if default_api:
        verify_default_api(port, headers)
    else:
        assert http(port, 'GET', '/api/auth/me', headers=headers)[0] == 404
    events_path = '/api/fixture/events' if default_api else ACCESS_EVENTS_URL
    events = f'ws://127.0.0.1:{port}{events_path}'
    with pytest.raises(InvalidStatus) as rejected:
        with connect(events, subprotocols=['invalid-fixture'], open_timeout=4):
            pytest.fail('Invalid credentials reached the permission event stream')
    assert rejected.value.response.status_code == 403

    with connect(events, subprotocols=[token], open_timeout=4, close_timeout=2) as ws:
        assert ws.subprotocol == token
        assert ws.response.headers['x-codeyun-web-runtime'] == 'nodejs'
        initial = json.loads(ws.recv(timeout=4))
        assert initial == {'type': 'access-context-revision', 'revision': json.loads(original[2])['revision']}
        ws.send('keep the client-to-Python direction open')
        stream = '/api/fixture/stream' if default_api else ACCESS_REVISION_URL
        status, reply, body = http(port, 'POST', stream + '?key=%2F&key=two',
                                   headers={**headers, 'Range': 'bytes=1-4', 'X-Real-IP': '192.0.2.4',
                                            'Forwarded': 'for=192.0.2.4',
                                            'Connection': 'X-Hop', 'X-Hop': 'fixture'},
                                   body=iter((b'st', b're')), encode_chunked=True)
        assert (status, body, reply['Content-Range']) == (206, b'stre', 'bytes 1-4/5')
        assert [item.split(';')[0] for item in reply.get_all('Set-Cookie')] == ['first=one', 'second=two']
        assert json.loads(ws.recv(timeout=4)) == {'type': 'access-context-changed', 'revision': 'fixture-changed'}

    end = time.monotonic() + 2
    while FEATURE_ACCESS_REVISION_ROOM in access_api.ws_manager.rooms and time.monotonic() < end:
        time.sleep(0.02)
    assert FEATURE_ACCESS_REVISION_ROOM not in access_api.ws_manager.rooms


def test_gateway_replays_bodyless_reads_while_python_starts():
    app = FastAPI()

    @app.get('/api/fixture/ready')
    def ready():
        return {'ready': True}

    version, _ = release_content(candidate.ROOT)
    node = candidate.node_script_command(candidate.ROOT / candidate.SERVER_FILE)[0]
    process = None
    with socket.socket() as reserved:
        reserved.bind(('127.0.0.1', 0))
        upstream = reserved.getsockname()[1]
    with socket.socket() as address:
        address.bind(('127.0.0.1', 0))
        port = address.getsockname()[1]
    release = candidate.SlotRelease(version, node, {}, python_port=upstream, default_api=True)
    try:
        process = candidate.start_worker(release, candidate.ROOT, port)
        reply = {}

        def read():
            try:
                reply['value'] = http(port, 'GET', '/api/fixture/ready')
            except Exception as error:  # noqa: BLE001 - surfaced below
                reply['error'] = error

        reader = Thread(target=read, daemon=True)
        reader.start()
        time.sleep(0.6)  # the first loopback attempts are refused
        # A replayed read must not extend a request that already streamed its body.
        started = time.monotonic()
        assert http(port, 'POST', '/api/fixture/ready', body=b'{}')[0] == 502
        assert time.monotonic() - started < 2
        with serve(app, upstream):
            reader.join(timeout=5)
            assert not reader.is_alive() and 'error' not in reply
            status, headers, body = reply['value']
            assert status == 200 and json.loads(body) == {'ready': True}
            assert headers['X-CodeYun-Web-Runtime'] == 'nodejs'
    finally:
        if process is not None:
            candidate.stop_worker(process)


def verify_default_api(port, authorization):
    status, headers, body = http(port, 'GET', '/api/auth/me', headers=authorization)
    assert status == 200 and json.loads(body) == {'username': 'gateway-fixture'}
    assert headers['X-CodeYun-Web-Runtime'] == 'nodejs'
    assert http(port, 'GET', '/api/auth/me')[0] == 401
    forwarded = {'Host': 'public.test', 'X-Forwarded-Proto': 'https',
                 'X-Forwarded-For': '192.0.2.7, 203.0.113.9'}
    status, headers, _ = http(port, 'GET', '/api/fixture/identity', headers=forwarded)
    assert status == 307 and headers['Location'] == 'https://public.test/api/fixture/identity/'
    status, _, body = http(port, 'GET', '/api/fixture/identity/', headers=forwarded)
    assert status == 200
    assert json.loads(body) == {'scheme': 'https', 'host': 'public.test', 'client': '203.0.113.9'}

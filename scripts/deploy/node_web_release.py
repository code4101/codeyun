"""Artifact and read-only HTTP contracts for both deployment slots."""
from __future__ import annotations

from dataclasses import dataclass, replace
from hashlib import sha256
from http.client import HTTPConnection
import json
from pathlib import Path
from typing import get_args
from urllib.parse import quote, unquote

from fastapi import HTTPException

from backend.core.mystia.catalog import (
    MystiaKind, get_mystia_asset_file, list_mystia_catalog_entries, load_mystia_catalog,
)
from backend.core.reference_data.exchange_rates import exchange_rate_store
from backend.core.volcano_princess.catalog import get_theater_image_path, load_theater_catalog

SERVER_FILE = Path('backend/services/web/server.mts')
GUIDE_FILE = Path('backend/core/guigubahuang/guide.json')
RELEASE_FILES = SERVER_FILE.with_name('release-files.json')
GUIDE_URL = '/api/guigubahuang/guide'
MYSTIA_URL = '/api/mystia/catalog'
MYSTIA_ASSET_PREFIX = '/api/mystia/asset/'
MYSTIA_ASSET_ROUTE = f'{MYSTIA_ASSET_PREFIX}{{relative_path}}'
MYSTIA_MISSING_ASSET = f'{MYSTIA_ASSET_PREFIX}__codeyun_node_web_missing__.png'
MYSTIA_KINDS = get_args(MystiaKind)
THEATER_URL = '/api/volcano-princess/theater'
THEATER_IMAGE_PREFIX = f'{THEATER_URL}/images/'
THEATER_IMAGE_PATTERN = f'^{THEATER_IMAGE_PREFIX}[^/]+$'
THEATER_IMAGE_ROUTE = f'{THEATER_IMAGE_PREFIX}{{image_id}}'
THEATER_MISSING_IMAGE = f'{THEATER_IMAGE_PREFIX}__codeyun_node_missing__'
AUDIO_URL = '/api/volcano-princess/audio'
AUDIO_ENTRY_ROUTE = f'{AUDIO_URL}/{{path_id}}'
AUDIO_ENTRY_PATTERN = f'^{AUDIO_URL}/[^/]+$'
EXCHANGE_URL = '/api/exchange-rates'
MUSIC_INSTRUMENTS_URL = '/api/music-tools/instrument-registry'
OPEN_SCORES_URL = '/api/music-tools/open-scores'
OPEN_SCORE_HEADER = 'X-CodeYun-Open-Score'
OPEN_SCORE_MISSING = f'{OPEN_SCORES_URL}/__codeyun_node_web_missing__'
MULTITRACK_LIBRARY_URL = '/api/music-tools/multitrack-library'
ZAOHUA_FURNACES_URL = '/api/zaohua/furnaces'
ZAOHUA_FURNACES_HEADER = 'X-CodeYun-Zaohua-Furnaces'
ACCESS_CONTEXT_URL = '/api/access/context'
ACCESS_REVISION_URL = f'{ACCESS_CONTEXT_URL}/revision'
ACCESS_EVENTS_URL = f'{ACCESS_CONTEXT_URL}/events'
ACCESS_ROUTES = (ACCESS_CONTEXT_URL, ACCESS_REVISION_URL, ACCESS_EVENTS_URL)
FREEBILL_RULES_URL = '/api/freebill/interpret-rules'
FREEBILL_RULES_HEADER = 'X-CodeYun-Freebill-Interpret-Rules'
FREEBILL_DASHBOARD_URL = '/api/freebill/dashboard'
FREEBILL_DASHBOARD_PROGRAM_URL = '/api/freebill/dashboard-program'
FREEBILL_DASHBOARD_HEADER = 'X-CodeYun-Freebill-Dashboard'
FREEBILL_RECORDS_URL = '/api/freebill/records'
FREEBILL_BRANCH_RECORDS_URL = '/api/freebill/category-branch-records'
FREEBILL_FILTERS_URL = '/api/freebill/filter-options'
FREEBILL_RECORDS_HEADER = 'X-CodeYun-Freebill-Records'
FREEBILL_FILTERS_HEADER = 'X-CodeYun-Freebill-Filters'
ADMIN_DOWNLOAD_CATALOG_URL = '/api/admin-downloads/catalog'
ADMIN_DOWNLOAD_METADATA_URL = '/api/admin-downloads/codeyun-node-probe/metadata'
ADMIN_DOWNLOAD_HEADER = 'X-CodeYun-Admin-Downloads'
AUTHOR_RESUME_URL = '/api/admin/author-resume'
AUTHOR_RESUME_HEADER = 'X-CodeYun-Author-Resume'
COMMON_SITE_LOGO_PROBE = '/api/common-sites/logo?site_url=https%3A%2F%2Fexample.com'
CALENDAR_WORKLOAD_URL = '/api/notes/calendar/workload'
CALENDAR_MEMOS_URL = '/api/notes/calendar/year-month-memos'
CALENDAR_SUMMARY_URL = '/api/notes/query-program/calendar-summary'
CALENDAR_SUMMARY_HEADER = 'X-CodeYun-Calendar-Summary'
# An authenticated-as-guest read checks the actual POST route with no note data.
CALENDAR_SUMMARY_PROBE = json.dumps({
    'query': {
        'program': {'select': {'rules': [{
            'action': 'include', 'matcher': {'kind': 'field', 'field': 'start_at', 'op': 'between', 'values': [0, 1]},
        }]}},
        'result': {'include_edges': False},
    },
    'buckets': [],
}, separators=(',', ':'))
NOTE_CATEGORY_PALETTE_URLS = ('/api/notes/category-palette', '/api/notes/type-palette')
CODEX_WEEKLY_QUOTA_URL = '/api/notes/codex-weekly-quota'
PAPER_DISCOVERY_URL = '/api/paper-research/discovery'
PAPER_DISCOVERY_HEADER = 'X-CodeYun-Paper-Discovery'
PAPER_AUTHOR_SEARCH_URL = '/api/paper-research/authors'
ACCOUNT_USAGE_URL = '/api/resources/account-usage'
TCG_META_URL = '/api/pokemon-tcg/meta'
TCG_CARDS_URL = '/api/pokemon-tcg/cards'
TCG_CATALOG_HEADER = 'X-CodeYun-Tcg-Catalog'
TCG_IMAGE_PREFIX = '/api/pokemon-tcg/images/'
TCG_IMAGE_HEADER = 'X-CodeYun-Tcg-Image'
EBOOK_RESOURCE_PROBE_URL = '/api/linux-do-books/__codeyun_gateway_probe__/resources/preview.png'
EBOOK_LIST_URL = '/api/linux-do-books'
EBOOK_DETAIL_PROBE_URL = f'{EBOOK_LIST_URL}/__codeyun_gateway_probe__'
SKILL_BOOK_READING_URL = '/api/skill-books/local/my-state'
JOB_EXPORT_URL = '/api/job-intel/jobs/export.csv'
PREPARATION_OVERVIEW_URL = '/api/notes-preparation'
PREPARATION_EVIDENCE_PROBE_URL = f'{PREPARATION_OVERVIEW_URL}/snapshots/{"0" * 64}?evidence_ids=probe'
PDF_SEARCH_PROBE_URL = '/api/pdf-documents/0/search'
MUSIC_JOB_PROBE_URLS = tuple(f'/api/music-tools/jobs/__codeyun_gateway_probe__/{suffix}'
                             for suffix in ('score', 'scores', 'log'))
VIDEO_VTT_PROBE_URL = '/api/video-study/BV0000000000/subtitles.vtt'
VIDEO_PERSONAL_SUBTITLE_PROBE_URL = '/api/video-study/BV0000000000/my-subtitles'
VIDEO_GROUP_PROBE_URL = '/api/video-study/groups/bilibili'
VIDEO_FILE_PROBES = {'/api/video-study/BV0000000000/media?ticket=invalid': 401,
                     f'/api/video-study/BV0000000000/keyframes/{"0" * 32}/image?ticket=invalid': 403}
DEFAULT_API_PROBES = (('/api/auth/me', 401), ('/api/__codeyun_gateway_probe__', 404))
ACCESS_EVENT_UPGRADE_HEADERS = (
    ('Connection', 'Upgrade'), ('Upgrade', 'websocket'),
    ('Sec-WebSocket-Version', '13'), ('Sec-WebSocket-Key', 'dGhlIHNhbXBsZSBub25jZQ=='),
)
EXACT_ROUTES = (GUIDE_URL, MYSTIA_URL, *(f'{MYSTIA_URL}/{kind}' for kind in MYSTIA_KINDS),
                THEATER_URL, AUDIO_URL, f'{AUDIO_URL}/meta', EXCHANGE_URL, MUSIC_INSTRUMENTS_URL, OPEN_SCORES_URL,
                MULTITRACK_LIBRARY_URL, *ACCESS_ROUTES)
ROUTES = (*EXACT_ROUTES, AUDIO_ENTRY_ROUTE, MYSTIA_ASSET_ROUTE, THEATER_IMAGE_ROUTE)
HEALTH = {'service': 'codeyun-web', 'status': 'ok'}
PYTHON_PORT = 8000


@dataclass(frozen=True)
class HttpProbe:
    body: object
    status: int = 200
    media_type: str | None = None
    native_header: str | None = None
    # None is an unobserved challenge. An empty string records its absence.
    www_authenticate: str | None = None

    def matches_authenticate(self, value: str) -> bool:
        return self.www_authenticate is None or self.www_authenticate == value

    def matches_body(self, body: bytes, media_type: str | None) -> bool:
        if isinstance(self.body, bytes):
            return self.body == body and self.media_type == media_type
        try:
            return json.loads(body) == self.body
        except (UnicodeError, ValueError):
            return False


def release_content(directory: Path, *, legacy: bool = False) -> tuple[str, dict[Path, bytes]]:
    if legacy:
        files = {path: (directory / path).read_bytes() for path in (SERVER_FILE, GUIDE_FILE)}
    else:
        manifest = (directory / RELEASE_FILES).read_bytes()
        files = {RELEASE_FILES: manifest}
        for name in json.loads(manifest):
            relative = Path(name)
            if relative.is_absolute() or relative.anchor or '..' in relative.parts or relative in files:
                raise ValueError(f'Invalid Node Web release file: {name}')
            files[relative] = (directory / relative).read_bytes()
        if not {SERVER_FILE, GUIDE_FILE} <= files.keys():
            raise ValueError('Node Web manifest must include the server and guide')
    digest = sha256()
    for content in files.values():
        digest.update(content if legacy else sha256(content).digest())
    return digest.hexdigest(), files


def protected_baselines(access: str, samples: dict[str, set[int]], *, media_type: str | None = None) -> dict[str, HttpProbe]:
    """Admit a release only if the original routes agree with the policy decision."""
    connection = HTTPConnection('127.0.0.1', PYTHON_PORT, timeout=4)
    try:
        connection.request('GET', access)
        decision = connection.getresponse()
        decision.read()
        if decision.status not in {204, 403}:
            raise RuntimeError(f'API policy baseline unavailable for {access} ({decision.status})')
        responses = {}
        for path, success_statuses in samples.items():
            connection.request('GET', path)
            original = connection.getresponse()
            body = original.read()
            expected = success_statuses if decision.status == 204 else {403}
            if original.status not in expected:
                raise RuntimeError(f'API authorization baseline unavailable for {path} ({decision.status}, {original.status})')
            challenge = original.getheader('WWW-Authenticate', '')
            if media_type and original.status == 200:
                if original.getheader('Content-Type') != media_type:
                    raise RuntimeError(f'Unexpected media type for {path}')
                responses[path] = HttpProbe(body, original.status, media_type, www_authenticate=challenge)
            else:
                responses[path] = HttpProbe(json.loads(body), original.status, www_authenticate=challenge)
        return responses
    finally:
        connection.close()


def exchange_baselines() -> dict[str, HttpProbe]:
    invalid_base = f'{EXCHANGE_URL}?base=BADINPUT'
    connection = HTTPConnection('127.0.0.1', PYTHON_PORT, timeout=4)
    try:
        # Invalid input is deterministic even while Python refreshes a due cache.
        connection.request('GET', invalid_base)
        original = connection.getresponse()
        error_payload = json.loads(original.read())
        if original.status != 422:
            raise RuntimeError(f'Unexpected exchange-rate validation baseline ({original.status})')
    finally:
        connection.close()
    samples = {invalid_base: HttpProbe(error_payload, 422)}
    store = exchange_rate_store()
    if not store.due():
        for base in ('USD', 'CNY'):
            samples[f'{EXCHANGE_URL}?base={base}'] = HttpProbe(store.snapshot(base))
    return samples


def local_http_baseline(path: str, expected: set[int], *, headers: dict[str, str] | None = None,
                        port: int = PYTHON_PORT, json_body: str | None = None) -> HttpProbe:
    connection = HTTPConnection('127.0.0.1', port, timeout=5)
    try:
        request_headers = headers or {}
        if json_body is not None:
            request_headers = {'Content-Type': 'application/json', **request_headers}
        connection.request('GET' if json_body is None else 'POST', path, body=json_body, headers=request_headers)
        response = connection.getresponse()
        body = response.read()
        if response.status not in expected:
            raise RuntimeError(f'Unexpected Python baseline for {path} ({response.status})')
        media_type = response.getheader('Content-Type')
        challenge = response.getheader('WWW-Authenticate', '')
        if media_type and media_type.split(';', 1)[0] == 'application/json':
            return HttpProbe(json.loads(body), response.status, www_authenticate=challenge)
        return HttpProbe(body, response.status, media_type, www_authenticate=challenge)
    finally:
        connection.close()


def default_api_baselines(port: int = PYTHON_PORT) -> dict[str, HttpProbe]:
    return {path: local_http_baseline(path, {status}, port=port) for path, status in DEFAULT_API_PROBES}


def tcg_image_baselines(cards: object, port: int = PYTHON_PORT) -> dict[str, HttpProbe]:
    missing = TCG_IMAGE_PREFIX + '__codeyun_gateway_missing__.png'
    probes = {missing: local_http_baseline(missing, {404}, port=port)}
    items = cards.get('items', []) if isinstance(cards, dict) else []
    for card in items:
        if not isinstance(card, dict):
            continue
        path = card.get('local_image_path')
        size = card.get('image_bytes')
        if not isinstance(path, str) or not isinstance(size, int) or not 0 < size <= 512 * 1024:
            continue
        relative = path.replace('\\', '/').removeprefix('images/')
        if any(part in ('', '.', '..') for part in relative.split('/')):
            continue
        url = TCG_IMAGE_PREFIX + quote(relative, safe='/')
        probe = local_http_baseline(url, {200, 404}, port=port)
        if probe.status == 200:
            probes[url] = replace(probe, native_header=TCG_IMAGE_HEADER)
            break
    return probes


def common_site_logo_baselines(port: int = PYTHON_PORT) -> dict[str, HttpProbe]:
    return {COMMON_SITE_LOGO_PROBE: local_http_baseline(COMMON_SITE_LOGO_PROBE, {401}, port=port)}


def author_resume_baselines(port: int = PYTHON_PORT) -> dict[str, HttpProbe]:
    results = {}
    for suffix in ('', '/latex', '/latex/2015/pages/1', '/latex/2015/source', f'/images/{"0" * 64}.png'):
        path = f'{AUTHOR_RESUME_URL}{suffix}'
        sample = local_http_baseline(path, {401}, port=port)
        results[path] = replace(sample, native_header=AUTHOR_RESUME_HEADER)
    return results


def admin_download_baselines(port: int = PYTHON_PORT) -> dict[str, HttpProbe]:
    results = {}
    for path in (ADMIN_DOWNLOAD_CATALOG_URL, ADMIN_DOWNLOAD_METADATA_URL):
        sample = local_http_baseline(path, {401}, port=port)
        results[path] = replace(sample, native_header=ADMIN_DOWNLOAD_HEADER)
    return results


def mystia_asset_baselines() -> dict[str, HttpProbe]:
    for entry in load_mystia_catalog().get('images', []):
        url = entry.get('url', '')
        if not url.startswith(MYSTIA_ASSET_PREFIX) or not url.lower().endswith('.png'):
            continue
        try:
            asset = get_mystia_asset_file(unquote(url.removeprefix(MYSTIA_ASSET_PREFIX)))
        except HTTPException:
            continue
        if 0 < asset.stat().st_size <= 128 * 1024:
            break
    else:
        raise RuntimeError('No small PNG is available for Mystia asset release verification')

    path = quote(unquote(url), safe='/')
    connection = HTTPConnection('127.0.0.1', PYTHON_PORT, timeout=5)
    try:
        connection.request('GET', path)
        response = connection.getresponse()
        data = response.read()
        if response.status != 200 or not data or response.getheader('Content-Type') != 'image/png':
            raise RuntimeError(f'Unexpected Mystia image baseline ({response.status})')
        return {
            path: HttpProbe(data, media_type='image/png'),
            MYSTIA_MISSING_ASSET: HttpProbe({'detail': '素材不存在：__codeyun_node_web_missing__.png'}, 404),
        }
    finally:
        connection.close()


def theater_image_baselines() -> dict[str, HttpProbe]:
    samples = {THEATER_MISSING_IMAGE: {404}}
    for row in load_theater_catalog().get('images', []):
        image_id = row.get('id') if isinstance(row, dict) else None
        if not isinstance(image_id, str) or not image_id or '/' in image_id:
            continue
        try:
            asset = get_theater_image_path(image_id)
        except HTTPException:
            continue
        if 0 < asset.stat().st_size <= 512 * 1024:
            samples[THEATER_IMAGE_PREFIX + quote(image_id, safe='')] = {200}
            break
    return protected_baselines(f'{THEATER_URL}/access', samples, media_type='image/png')


def zaohua_furnace_baselines() -> dict[str, HttpProbe]:
    path = ZAOHUA_FURNACES_URL
    samples = {
        f'{path}/meta': 200,
        f'{path}?page_size=3&sort_by=grade&sort_order=desc': 200,
        f'{path}?sort_by=invalid&page=0&page_size=201': 422,
        f'{path}/invalid-id': 422,
    }
    baseline = {url: local_http_baseline(url, {status}) for url, status in samples.items()}
    listing = baseline[f'{path}?page_size=3&sort_by=grade&sort_order=desc'].body
    if not isinstance(listing, dict) or not listing.get('items') or type(listing['items'][0]['item_id']) is not int:
        raise RuntimeError('Original furnace catalog is empty or has no valid furnace identifier')
    detail = f"{path}/{listing['items'][0]['item_id']}"
    baseline[detail] = local_http_baseline(detail, {200})
    return {url: replace(probe, native_header=ZAOHUA_FURNACES_HEADER)
            for url, probe in baseline.items()}


def open_score_detail_baselines() -> dict[str, HttpProbe]:
    from backend.core.freebill.open_score_library import has_cached_open_score, list_open_score_works

    samples = {OPEN_SCORE_MISSING: 404}
    # Exercise a real projection when the parser has already produced one. Staging
    # must not warm a cold catalog or depend on the external MIDI download sites.
    for work in list_open_score_works():
        if has_cached_open_score(work['id']):
            samples[f"{OPEN_SCORES_URL}/{quote(work['id'], safe='')}"] = 200
            break
    probes = {path: local_http_baseline(path, {status}) for path, status in samples.items()}
    return {path: replace(probe, native_header=OPEN_SCORE_HEADER) for path, probe in probes.items()}


def expected_responses(guide: object, *, mystia: bool, theater: bool = False, theater_images: bool = False,
                       audio: bool = False, exchange: bool = False,
                       music_instruments: bool = False, open_scores: bool = False, multitrack_library: bool = False,
                       mystia_assets: bool = False, access_gateway: bool = False,
                       zaohua_furnaces: bool = False, open_score_details: bool = False) -> dict[str, HttpProbe]:
    responses = {'/health': HttpProbe(HEALTH), GUIDE_URL: HttpProbe(guide)}
    if mystia:
        try:
            catalog = load_mystia_catalog()
            summary = {key: catalog.get(key, {}) for key in ('schema_version', 'source', 'stats')}
            responses[MYSTIA_URL] = HttpProbe(summary)
            for kind in MYSTIA_KINDS:
                responses[f'{MYSTIA_URL}/{kind}?page_size=1'] = HttpProbe(list_mystia_catalog_entries(kind, page_size=1))
        except HTTPException as error:
            raise RuntimeError('Could not load the Mystia catalog baseline') from error
    if theater:
        responses.update(protected_baselines(f'{THEATER_URL}/access', {THEATER_URL: {200}}))
    if theater_images:
        responses.update(theater_image_baselines())
    if audio:
        access = '/api/volcano-princess/access/audio'
        list_sample = f'{AUDIO_URL}?page_size=1'
        samples = {f'{AUDIO_URL}/meta': {200}, list_sample: {200}, f'{AUDIO_URL}/0': {200, 404}}
        audio_responses = protected_baselines(access, samples)
        first = audio_responses[list_sample]
        if first.status == 200 and first.body['items']:
            path_id = first.body['items'][0]['path_id']
            if type(path_id) is not int:
                raise RuntimeError('Unexpected audio entry id in the original catalog')
            entry = f'{AUDIO_URL}/{path_id}'
            audio_responses.update(protected_baselines(access, {entry: {200}}))
        responses.update(audio_responses)
    if exchange:
        responses.update(exchange_baselines())
    if music_instruments:
        responses[MUSIC_INSTRUMENTS_URL] = local_http_baseline(MUSIC_INSTRUMENTS_URL, {200, 404})
    if open_scores:
        responses[OPEN_SCORES_URL] = local_http_baseline(OPEN_SCORES_URL, {200})
    if open_score_details:
        responses.update(open_score_detail_baselines())
    if multitrack_library:
        responses[MULTITRACK_LIBRARY_URL] = local_http_baseline(MULTITRACK_LIBRARY_URL, {200})
    if zaohua_furnaces:
        responses.update(zaohua_furnace_baselines())
    if mystia_assets:
        responses.update(mystia_asset_baselines())
    if access_gateway:
        responses[ACCESS_CONTEXT_URL] = local_http_baseline(ACCESS_CONTEXT_URL, {200})
        responses[ACCESS_REVISION_URL] = local_http_baseline(ACCESS_REVISION_URL, {401})
        responses[ACCESS_EVENTS_URL] = local_http_baseline(ACCESS_EVENTS_URL, {403}, headers=dict(ACCESS_EVENT_UPGRADE_HEADERS))
    return responses

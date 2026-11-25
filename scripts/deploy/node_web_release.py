"""Artifact and read-only HTTP contracts for both deployment slots."""
from __future__ import annotations

from dataclasses import dataclass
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
AUDIO_URL = '/api/volcano-princess/audio'
AUDIO_ENTRY_ROUTE = f'{AUDIO_URL}/{{path_id}}'
AUDIO_ENTRY_PATTERN = f'^{AUDIO_URL}/[^/]+$'
EXCHANGE_URL = '/api/exchange-rates'
MUSIC_INSTRUMENTS_URL = '/api/music-tools/instrument-registry'
OPEN_SCORES_URL = '/api/music-tools/open-scores'
EXACT_ROUTES = (GUIDE_URL, MYSTIA_URL, *(f'{MYSTIA_URL}/{kind}' for kind in MYSTIA_KINDS),
                THEATER_URL, AUDIO_URL, f'{AUDIO_URL}/meta', EXCHANGE_URL, MUSIC_INSTRUMENTS_URL, OPEN_SCORES_URL)
ROUTES = (*EXACT_ROUTES, AUDIO_ENTRY_ROUTE, MYSTIA_ASSET_ROUTE)
HEALTH = {'service': 'codeyun-web', 'status': 'ok'}
PYTHON_PORT = 8000


@dataclass(frozen=True)
class HttpProbe:
    body: object
    status: int = 200
    media_type: str | None = None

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


def protected_baselines(access: str, samples: dict[str, set[int]]) -> dict[str, HttpProbe]:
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
            responses[path] = HttpProbe(json.loads(body), original.status)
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


def music_catalog_baseline(path: str, expected: set[int]) -> HttpProbe:
    connection = HTTPConnection('127.0.0.1', PYTHON_PORT, timeout=5)
    try:
        connection.request('GET', path)
        response = connection.getresponse()
        body = response.read()
        if response.status not in expected:
            raise RuntimeError(f'Unexpected music catalog baseline for {path} ({response.status})')
        return HttpProbe(json.loads(body), response.status)
    finally:
        connection.close()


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


def expected_responses(guide: object, *, mystia: bool, theater: bool = False,
                       audio: bool = False, exchange: bool = False,
                       music_instruments: bool = False, open_scores: bool = False,
                       mystia_assets: bool = False) -> dict[str, HttpProbe]:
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
        responses[MUSIC_INSTRUMENTS_URL] = music_catalog_baseline(MUSIC_INSTRUMENTS_URL, {200, 404})
    if open_scores:
        responses[OPEN_SCORES_URL] = music_catalog_baseline(OPEN_SCORES_URL, {200})
    if mystia_assets:
        responses.update(mystia_asset_baselines())
    return responses

"""Artifact and read-only HTTP contracts for both deployment slots."""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from http.client import HTTPConnection
import json
from pathlib import Path
from typing import get_args

from fastapi import HTTPException

from backend.core.mystia.catalog import MystiaKind, list_mystia_catalog_entries, load_mystia_catalog

SERVER_FILE = Path('backend/services/web/server.mts')
GUIDE_FILE = Path('backend/core/guigubahuang/guide.json')
RELEASE_FILES = SERVER_FILE.with_name('release-files.json')
GUIDE_URL = '/api/guigubahuang/guide'
MYSTIA_URL = '/api/mystia/catalog'
MYSTIA_KINDS = get_args(MystiaKind)
THEATER_URL = '/api/volcano-princess/theater'
AUDIO_URL = '/api/volcano-princess/audio'
AUDIO_ENTRY_ROUTE = f'{AUDIO_URL}/{{path_id}}'
AUDIO_ENTRY_PATTERN = f'^{AUDIO_URL}/[^/]+$'
EXACT_ROUTES = (GUIDE_URL, MYSTIA_URL, *(f'{MYSTIA_URL}/{kind}' for kind in MYSTIA_KINDS),
                THEATER_URL, AUDIO_URL, f'{AUDIO_URL}/meta')
ROUTES = (*EXACT_ROUTES, AUDIO_ENTRY_ROUTE)
HEALTH = {'service': 'codeyun-web', 'status': 'ok'}
PYTHON_PORT = 8000


@dataclass(frozen=True)
class HttpProbe:
    body: object
    status: int = 200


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


def expected_responses(guide: object, *, mystia: bool, theater: bool = False,
                       audio: bool = False) -> dict[str, HttpProbe]:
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
    return responses

"""Per-site dedup ledger for skilldep material downloads.

Mirrors ``media_sync.sources.PixivStateStore``: rows keyed by the source
site's own ID, status ``pending/done/error``, ``pending()`` resumes
``pending+error``, and ``done`` only counts while the file is still on disk.

One SQLite file per site under ``F:/data/m2610skilldep/_state/<site>.sqlite``
with two layers:

* ``sources`` — (site, list_key): whether a list page / API was analysed, how
  far it was paged, so researched sources are not analysed again;
* ``items`` — (site, remote_id) unique: one remote file, shared across
  materials, so a file another material already fetched is reused, not refetched.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable
from urllib.parse import urlparse

from .storage_layout import FINAL_LOCAL_ROOT

DEFAULT_STATE_DIR = FINAL_LOCAL_ROOT / '_state'
STATUSES = ('pending', 'done', 'error')


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def site_of(url: str) -> str:
    host = (urlparse(url).hostname or '').lower()
    return host[4:] if host.startswith('www.') else host


def remote_id_from_url(url: str) -> str:
    """Site-local ID: last numeric path segment, else path+query."""
    parsed = urlparse(url)
    nums = re.findall(r'(?<![A-Za-z0-9])(\d{3,})(?![A-Za-z0-9])', parsed.path)
    if nums:
        return nums[-1]
    rid = parsed.path.strip('/') or '/'
    return f'{rid}?{parsed.query}' if parsed.query else rid


def atomic_write_bytes(path: Path, data: bytes) -> Path:
    """Write via a sibling ``.part`` file, then rename into place."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + '.part')
    part.write_bytes(data)
    os.replace(part, path)
    return path


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


class SiteLedger:
    def __init__(self, site: str, *, state_dir: Path | None = None,
                 id_from_url: Callable[[str], str] = remote_id_from_url):
        self.site = site
        self.state_dir = Path(state_dir or DEFAULT_STATE_DIR)
        self.db_path = self.state_dir / f'{site}.sqlite'
        self.id_from_url = id_from_url

    def connect(self) -> sqlite3.Connection:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS sources (
                site TEXT NOT NULL,
                list_key TEXT NOT NULL,
                analyzed INTEGER NOT NULL DEFAULT 0,
                page INTEGER NOT NULL DEFAULT 0,
                total_pages INTEGER,
                last_analyzed_at TEXT,
                PRIMARY KEY (site, list_key)
            );
            CREATE TABLE IF NOT EXISTS items (
                site TEXT NOT NULL,
                remote_id TEXT NOT NULL,
                url TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'pending',
                path TEXT,
                sha256 TEXT,
                material_id TEXT,
                attempts INTEGER NOT NULL DEFAULT 0,
                error TEXT,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (site, remote_id)
            );
            CREATE INDEX IF NOT EXISTS items_status ON items (site, status);
            """
        )
        return conn

    # ---- items -------------------------------------------------------
    def upsert_discovered(self, ids: Iterable[str | tuple[str, str]], *,
                          material_id: str | None = None) -> int:
        """Register ``remote_id`` or ``(remote_id, url)``; never resets done/error rows."""
        now, n = _now(), 0
        with self.connect() as conn:
            for entry in ids:
                rid, url = (entry, '') if isinstance(entry, str) else entry
                cur = conn.execute(
                    'INSERT INTO items (site, remote_id, url, material_id, updated_at) '
                    'VALUES (?, ?, ?, ?, ?) ON CONFLICT(site, remote_id) DO UPDATE SET '
                    "url = CASE WHEN excluded.url != '' THEN excluded.url ELSE items.url END",
                    (self.site, str(rid), url, material_id, now),
                )
                n += cur.rowcount
        return n

    def pending(self, limit: int | None = None) -> list[dict]:
        """``pending`` + ``error`` rows to (re)try, plus ``done`` rows whose file vanished."""
        with self.connect() as conn:
            rows = conn.execute(
                'SELECT * FROM items WHERE site = ? ORDER BY attempts, updated_at', (self.site,)
            ).fetchall()
        out = []
        for row in rows:
            if row['status'] == 'done' and row['path'] and Path(row['path']).exists():
                continue
            out.append(dict(row))
            if limit is not None and len(out) >= limit:
                break
        return out

    def mark_done(self, remote_id: str, path: Path | str, sha256: str | None = None, *,
                  material_id: str | None = None, url: str = '') -> None:
        now = _now()
        with self.connect() as conn:
            conn.execute(
                'INSERT INTO items (site, remote_id, url, status, path, sha256, material_id, attempts, updated_at) '
                "VALUES (?, ?, ?, 'done', ?, ?, ?, 1, ?) ON CONFLICT(site, remote_id) DO UPDATE SET "
                "status = 'done', path = excluded.path, sha256 = excluded.sha256, error = NULL, "
                'attempts = items.attempts + 1, updated_at = excluded.updated_at, '
                'material_id = COALESCE(excluded.material_id, items.material_id), '
                "url = CASE WHEN excluded.url != '' THEN excluded.url ELSE items.url END",
                (self.site, str(remote_id), url, str(path), sha256, material_id, now),
            )

    def mark_error(self, remote_id: str, error: str) -> None:
        now = _now()
        with self.connect() as conn:
            conn.execute(
                'INSERT INTO items (site, remote_id, status, attempts, error, updated_at) '
                "VALUES (?, ?, 'error', 1, ?, ?) ON CONFLICT(site, remote_id) DO UPDATE SET "
                "status = 'error', error = excluded.error, attempts = items.attempts + 1, "
                'updated_at = excluded.updated_at',
                (self.site, str(remote_id), str(error)[:2000], now),
            )

    def get(self, remote_id: str) -> dict | None:
        with self.connect() as conn:
            row = conn.execute('SELECT * FROM items WHERE site = ? AND remote_id = ?',
                               (self.site, str(remote_id))).fetchone()
        return dict(row) if row else None

    def is_done(self, remote_id: str) -> bool:
        return self.reusable_path(remote_id) is not None

    def reusable_path(self, remote_id: str) -> Path | None:
        """Path of a done download still on disk, whichever material fetched it."""
        row = self.get(remote_id)
        if row and row['status'] == 'done' and row['path'] and Path(row['path']).exists():
            return Path(row['path'])
        return None

    # ---- sources -----------------------------------------------------
    def source_state(self, list_key: str) -> dict | None:
        with self.connect() as conn:
            row = conn.execute('SELECT * FROM sources WHERE site = ? AND list_key = ?',
                               (self.site, list_key)).fetchone()
        return dict(row) if row else None

    def save_source_state(self, list_key: str, *, page: int, total_pages: int | None = None,
                          analyzed: bool | None = None) -> None:
        if analyzed is None:
            known = total_pages if total_pages is not None else (self.source_state(list_key) or {}).get('total_pages')
            analyzed = known is not None and page >= known
        with self.connect() as conn:
            conn.execute(
                'INSERT INTO sources (site, list_key, analyzed, page, total_pages, last_analyzed_at) '
                'VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(site, list_key) DO UPDATE SET '
                'analyzed = excluded.analyzed, page = excluded.page, '
                'total_pages = COALESCE(excluded.total_pages, sources.total_pages), '
                'last_analyzed_at = excluded.last_analyzed_at',
                (self.site, list_key, int(bool(analyzed)), page, total_pages, _now()),
            )

    # ---- backfill ----------------------------------------------------
    def import_existing(self, package_dir: Path | str) -> dict:
        """Register files an existing package already holds as ``done``.

        Reads ``evidence/download-manifest.json``; only entries of this site are
        taken. The manifest path is resolved under ``data/`` (or the package
        root); a missing one falls back to a same-size+sha256 file in ``data/``,
        then to the extracted directory / ``data/`` for unpacked archives.
        """
        pkg = Path(package_dir)
        manifest_path = pkg / 'evidence' / 'download-manifest.json'
        stats = {'imported': 0, 'skipped_other_site': 0, 'missing': 0}
        if not manifest_path.exists():
            return stats
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        material_id = manifest.get('material_id')
        data_dir = pkg / 'data'
        extracted = {e.get('url'): e for e in manifest.get('extracted') or []}
        data_files: list[Path] | None = None
        files = manifest.get('files') or []
        # Older manifests key ``files`` by URL / list key and name the URL ``source_url``.
        entries = [{**e, 'url': e.get('url') or e.get('source_url') or ''}
                   for e in (files.values() if isinstance(files, dict) else files)]
        for entry in entries:
            url = entry.get('final_url') or entry.get('url') or ''
            if site_of(entry.get('url') or url) != self.site and site_of(url) != self.site:
                stats['skipped_other_site'] += 1
                continue
            rel = entry.get('path') or ''
            found = next((p for p in (data_dir / rel, pkg / rel, data_dir / Path(rel).name)
                          if rel and p.is_file()), None)
            sha = entry.get('sha256')
            if found is None and sha and data_dir.is_dir():
                if data_files is None:
                    data_files = [p for p in data_dir.rglob('*') if p.is_file()]
                size = entry.get('size_bytes')
                found = next((p for p in data_files
                              if (size is None or p.stat().st_size == size) and _sha256(p) == sha), None)
            if found is None and entry.get('url') in extracted:
                d = data_dir / (extracted[entry['url']].get('dir') or '')
                found = d if d.exists() else (data_dir if data_dir.is_dir() else None)
            if found is None:
                stats['missing'] += 1
                continue
            self.mark_done(self.id_from_url(entry.get('url') or url), found, sha,
                           material_id=material_id, url=entry.get('url') or url)
            stats['imported'] += 1
        return stats

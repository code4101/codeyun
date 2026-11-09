"""Write one finalized SkillDep material package.

A package is ``storage_layout.local_dir(...)`` holding::

    data/...            the deliverable itself: documents for direct use, named by title (no 原件/结构化 subdirs)
    originals/...       raw source forms that are not deliverables (crawled HTML, API JSON, zips), kept outside data/;
                        also the in-package landing area: downloads go straight here, no separate staging
                        (``finalize_in_place`` then moves/indexes them without copying bytes)
    evidence/...        processing evidence (e.g. word-conversion.json)
    schema.json         field definitions, required only when structured records are declared
    provenance.json     source URL, staging manifest path/SHA, notes, gaps (always required)
    manifest.json       per-file SHA-256/bytes, ``kind`` or record count, scope + status
    manifest-history/   the package's own earlier manifests
    README.md / 说明.md  optional data notes for downstream users
    LICENSE / licenses/ optional license texts

Nothing else belongs at the top level (``DELIVERABLE_TOP``); ``write_package`` rejects it.
Storage rule (2026-10-26, replaces "originals stay in staging as backup"): each material is stored
once on mf, as this package.  The staging area ``F:/CodeYun/materials/m2610skilldependency`` is only
a temporary landing spot for downloads/unpacking, not a backup of originals: content is moved (not
copied) into ``data/``, seller ads and other non-material files are deleted, and once the package is
registered the material's staging directory is emptied and removed.  Packages of accepted materials
(``plan/accepted``) stay locked.

Native files are first-class deliverables.  A substantive, readable PDF, image,
Word, Excel, HTML, text or data file is packaged byte-for-byte and declared in
``native={path: kind}`` (``NATIVE_KINDS``); it may be the whole package.  No
conversion to CSV/JSONL, OCR, parsing, schema or row count is required; native
files carry ``records: null``, never a made-up row count.  Excel workbooks keep
their sheets, formulas and styles because their bytes are not touched.
``records`` stays optional for derived tables that really exist.

``status`` is ``finalized`` when the package holds at least one substantive
deliverable (a native file passing its format check, or a ``data/`` file with
records > 0); otherwise ``partial`` with ``pending`` reasons.  The native check
only sniffs bytes: the declared kind must match the file signature (an HTML error
page saved as ``.xls`` is rejected) and an HTML page needs visible text outside
links/navigation, so catalog, login, error and link-listing shells are not
upgraded to content.  Choosing which files are substantive stays with the caller;
a hash inventory alone is not a deliverable.

Shell directories are not content: when ``data/`` (or a legacy ``originals/seller-ad-backup/``) holds only
one directory and no file -- a store item name, "您拍的资料在这里", a share name -- that layer is
peeled off, repeatedly, so the first level with several children or a file sits directly under the
root.  This is the default for ``write_package``/``rewrite_package``; ``strip_package_shells`` applies
it to an existing package by renaming.  ``provenance.json`` records each removed prefix.

Writes are atomic and never overwrite: files go to a sibling ``.tmp-<id>``
directory which is renamed into place.  An existing package with the same
content fingerprint is reported ``unchanged``; a different one is ``conflict``
(left untouched for the owner to inspect).  Staging inputs are only read.
Correcting an existing package's file set goes through ``rewrite_package``
(verified backup first, rollback on error); ``revise_manifest`` only edits metadata.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import zipfile
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Iterable

MANIFEST_SCHEMA = 'codeyun.skilldep_final_package/v1'
MANIFEST_KEYS = ('schema', 'material_id', 'status', 'content_fingerprint', 'records_total', 'files')
_RESERVED_TOP = ('manifest.json', 'manifest-history')
DELIVERABLE_DIRS = ('data', 'originals', 'evidence', 'licenses')  # plus the generated manifest.json / manifest-history/
DELIVERABLE_FILES = ('schema.json', 'provenance.json', 'README.md', '说明.md', 'LICENSE', 'LICENSE.md', 'LICENSE.txt')
DELIVERABLE_TOP = DELIVERABLE_DIRS + DELIVERABLE_FILES + _RESERVED_TOP
SLIM_REASON = 'data/ 只放交付文件，原件放 originals/、处理证据放 evidence/：素材剪切进包只存一份，非素材文件删除，中转目录登记后删除'
_GENERATED_KEYS = ('schema', 'material_id', 'status', 'finalized_at', 'content_fingerprint', 'scope', 'source',
                   'records_total', 'files', 'pending', 'manifest_revision', 'previous_manifest_sha256',
                   'revision_reason', 'revised_at')
NATIVE_KINDS = ('pdf', 'excel', 'word', 'presentation', 'image', 'html', 'text', 'data')
# roots whose single-child wrapper dirs are peeled off; containers/ and nested-containers/ are unpack traces, not shells
SHELL_ROOTS = ('data/', 'originals/seller-ad-backup/', 'originals/advertisements/', 'originals/seller-advertisement/')
HTML_MIN_TEXT = 200  # visible characters outside links/navigation for an HTML page to count as content
_OLE = b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'
_OOXML = {'excel': b'xl/', 'word': b'word/', 'presentation': b'ppt/'}
_IMAGE_MAGIC = (b'\x89PNG\r\n\x1a\n', b'\xff\xd8\xff', b'GIF87a', b'GIF89a', b'BM', b'II*\x00', b'MM\x00*')
ARCHIVE_SUFFIXES = ('.zip', '.7z', '.rar')
# seller notes such as 解压密码.txt: a delivered package must open without passwords or extra steps
_PASSWORD_NOTE = re.compile(r'(解压密码|^密码|password|passwd)[^/]*\.txt$', re.I)
_HTML_HEAD = re.compile(rb'^\s*(<!--.*?-->\s*)*<(!doctype\s+html|html|head|body)\b', re.I | re.S)


class _PageText(HTMLParser):
    """Counts visible characters outside links, navigation chrome, scripts and the title."""
    SKIP = {'a', 'nav', 'header', 'footer', 'script', 'style', 'title', 'noscript', 'select', 'button'}

    def __init__(self):
        super().__init__()
        self.depth, self.chars = 0, 0

    def handle_starttag(self, tag, attrs):
        self.depth += tag in self.SKIP

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.depth:
            self.depth -= 1

    def handle_data(self, data):
        if not self.depth:
            self.chars += len(''.join(data.split()))


def native_problem(kind: str, data: bytes) -> str | None:
    """Why ``data`` is not a usable native ``kind`` deliverable, or ``None`` when it is (bytes only)."""
    if kind not in NATIVE_KINDS:
        return f'unknown native kind {kind!r}'
    if not data:
        return 'empty file'
    head = data[:4096]
    if kind == 'pdf':
        ok = b'%PDF-' in data[:1024]
    elif kind in _OOXML:
        ok = data.startswith(_OLE) or (data.startswith(b'PK\x03\x04') and _OOXML[kind] in data)
    elif kind == 'image':
        ok = data.startswith(_IMAGE_MAGIC) or (data[:4] == b'RIFF' and data[8:12] == b'WEBP') or b'<svg' in head
    elif kind == 'html':
        page = _PageText()
        for enc in ('utf-8', 'gb18030', 'latin-1'):
            try:
                page.feed(data.decode(enc))
                break
            except UnicodeDecodeError:
                continue
        page.close()
        ok = page.chars >= HTML_MIN_TEXT
        if not ok:
            return f'html has {page.chars} visible characters outside links/navigation (< {HTML_MIN_TEXT})'
    else:  # text / data: anything but an HTML page in disguise
        ok = not _HTML_HEAD.match(head)
    return None if ok else f'bytes do not look like {kind}'


def package_path(rel: str) -> str:
    """Validate a package-relative POSIX path; reject absolute, traversal and reserved names."""
    if not isinstance(rel, str) or not rel or '\\' in rel or ':' in rel or rel.startswith('/'):
        raise ValueError(f'invalid package path {rel!r}')
    parts = PurePosixPath(rel).parts
    if any(p in ('', '.', '..') or p.startswith('.') for p in parts) or '/'.join(parts) != rel:
        raise ValueError(f'invalid package path {rel!r}')
    if parts[0] in _RESERVED_TOP:
        raise ValueError(f'reserved package path {rel!r}')
    return rel


def is_deliverable(rel: str) -> bool:
    """Whether package path ``rel`` may sit in a delivered package (``DELIVERABLE_DIRS``/``DELIVERABLE_FILES``)."""
    head, _, rest = package_path(rel).partition('/')
    return head in DELIVERABLE_DIRS if rest else head in DELIVERABLE_FILES


def is_password_note(rel: str) -> bool:
    """Whether package path ``rel`` is an archive-password note (``解压密码.txt``, ``password.txt``...)."""
    return bool(_PASSWORD_NOTE.search(rel.rpartition('/')[2]))


def archive_encrypted(path: Path | str) -> bool:
    """Whether the archive at ``path`` needs a password to list or extract (7z; zip-only fallback)."""
    path = Path(path)
    if seven := shutil.which('7z'):
        out = subprocess.run([seven, 'l', '-slt', '-p', '-sccUTF-8', str(path)], capture_output=True,
                             stdin=subprocess.DEVNULL, encoding='utf-8', errors='replace')
        text = out.stdout + out.stderr
        return any(m in text for m in ('Encrypted = +', 'Wrong password', 'Can not open encrypted'))
    if path.suffix.lower() == '.zip':
        with zipfile.ZipFile(path) as z:
            return any(i.flag_bits & 1 for i in z.infolist())
    raise ValueError(f'7z not found, cannot check {path} for encryption')


def password_problems(target: Path, rels: Iterable[str]) -> list[str]:
    """Package paths that would force a password on downstream users: password notes, encrypted archives."""
    return [r for r in sorted(rels) if is_password_note(r)
            or (r.lower().endswith(ARCHIVE_SUFFIXES) and archive_encrypted(Path(target) / r))]


_NOTE_PASSWORD = re.compile(r'(?:解压密码|密码|password|passwd)\s*[:：=]\s*([^\s【】()（）]+)', re.I)
UNOPENED_DIR = 'evidence/unopened-encrypted'


def note_passwords(path: Path) -> list[str]:
    """Passwords stated by a seller password note: its file name (``解压密码=xxx.txt``) and ``密码：xxx`` lines."""
    path = Path(path)
    found = _NOTE_PASSWORD.findall(path.name[:-4] if path.name.lower().endswith('.txt') else path.name)
    raw = path.read_bytes()[:65536]
    for enc in ('utf-8-sig', 'gb18030'):
        try:
            found += _NOTE_PASSWORD.findall(raw.decode(enc))
            break
        except UnicodeDecodeError:
            continue
    return list(dict.fromkeys(f.strip() for f in found if f.strip()))


def _clean_extraction(out: Path) -> tuple[list[str], list[str]]:
    """Drop symlinks, hidden entries, ``__MACOSX`` and password notes from ``out``; return (dropped, note passwords)."""
    dropped, found = [], []
    for path in sorted(out.rglob('*'), key=lambda p: len(p.parts)):
        if not path.exists() and not path.is_symlink():
            continue
        parts = path.relative_to(out).parts
        note = path.is_file() and not path.is_symlink() and is_password_note(parts[-1])
        if note:
            found += note_passwords(path)
        if path.is_symlink() or any(p.startswith('.') or p == '__MACOSX' for p in parts) or note:
            dropped.append('/'.join(parts))
            shutil.rmtree(path) if path.is_dir() and not path.is_symlink() else path.unlink()
    return dropped, found


def _unpack_nested(src: Path, scratch: Path, seven: str, candidates: list[str]) -> tuple[list[dict], list[Path]]:
    """Unpack every encrypted archive under ``src`` in place, trying ``candidates`` (grown by notes found inside).

    An opened archive is replaced by its single top directory, or a directory named after its stem; an
    archive no candidate opens stays in place.  Returns (opened records, unopened archive paths)."""
    opened: list[dict] = []
    tried: dict[Path, int] = {}  # archive -> number of candidates already tried
    k = 0
    while True:
        todo = [p for p in sorted(src.rglob('*')) if p.is_file() and p.suffix.lower() in ARCHIVE_SUFFIXES
                and tried.get(p, 0) < len(candidates) and archive_encrypted(p)]
        if not todo:
            break
        for arc in todo:
            for pw in candidates[tried.get(arc, 0):]:
                k += 1
                out = scratch / f'n{k}'
                run = subprocess.run([seven, 'x', '-y', f'-p{pw}', f'-o{out}', str(arc)], capture_output=True,
                                     stdin=subprocess.DEVNULL, encoding='utf-8', errors='replace')
                if run.returncode:
                    shutil.rmtree(out, ignore_errors=True)
                    continue
                dropped, found = _clean_extraction(out)
                candidates += [f for f in found if f not in candidates]
                children = os.listdir(out)
                inner = out / children[0] if len(children) == 1 and (out / children[0]).is_dir() else out
                dst = arc.parent / (inner.name if inner != out else arc.stem)
                if dst.exists():
                    dst = arc.parent / arc.stem
                if dst.exists():
                    raise ValueError(f'name clash unpacking nested {arc}: {dst}')
                opened.append({'archive': arc.relative_to(src).as_posix(), 'bytes': arc.stat().st_size,
                               'sha256': sha256_file(arc), 'password_index': candidates.index(pw),
                               'extracted_to': dst.relative_to(src).as_posix() + '/', 'dropped_entries': dropped})
                os.rename(inner, dst)
                shutil.rmtree(out, ignore_errors=True)
                arc.unlink()
                tried.pop(arc, None)
                break
            else:
                tried[arc] = len(candidates)
    return opened, sorted(p for p in tried if p.exists())


class AcceptedPackageLocked(PermissionError):
    """Refusal to touch the package of an accepted material (or when acceptance cannot be checked)."""


def fetch_accepted_ids() -> set[str]:
    """Accepted material IDs from CodeHub ``plan/accepted``; any failure raises ``AcceptedPackageLocked``."""
    from backend.core.skilldep_materials.codehub import CodeHubSkillDep

    try:
        return set(CodeHubSkillDep(timeout=15, retries=2).accepted())
    except Exception as exc:  # unknown acceptance -> refuse rather than risk an accepted package
        raise AcceptedPackageLocked(f'无法从 CodeHub 读取合格素材列表（{type(exc).__name__}: {str(exc)[:200]}），'
                                    '无法确认素材是否已合格锁定，拒绝改动成品包') from exc


accepted_ids_source = fetch_accepted_ids  # replaceable in tests


def package_material_ids(target: Path, material_id: str | None = None) -> set[str]:
    """Material IDs a package path may belong to: ``material_id``, the ``<名称>_<id>`` dir suffix, manifest id."""
    target = Path(target)
    ids = {material_id} if material_id else set()
    if '_' in target.name:
        ids.add(target.name.rpartition('_')[2])
    try:
        ids.add(json.loads((target / 'manifest.json').read_bytes())['material_id'])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {i for i in ids if isinstance(i, str) and i}


def ensure_not_accepted(target: Path, material_id: str | None = None) -> None:
    """Raise ``AcceptedPackageLocked`` unless ``target`` provably belongs to no accepted material.

    Accepted ("合格") packages are locked: no write, revision, rewrite, move or delete.  Must run
    before any disk change; an unreachable CodeHub or an unidentifiable package also refuses."""
    ids = package_material_ids(target, material_id)
    if not ids:
        raise AcceptedPackageLocked(f'无法确定成品包 {target} 所属素材 id，无法核对合格锁定，拒绝改动')
    if locked := sorted(ids & set(accepted_ids_source())):
        raise AcceptedPackageLocked(f'素材 {", ".join(locked)} 已合格（CodeHub plan/accepted），'
                                    f'成品包已锁定，不允许写入/修改/删除/移动：{target}')


def _inside(base: Path, rel: str) -> Path:
    path = (base / package_path(rel)).resolve()
    if not path.is_relative_to(base.resolve()):
        raise ValueError(f'package path escapes {base}: {rel!r}')
    return path


def _fingerprint(entries: list[dict[str, Any]]) -> str:
    return sha256_bytes(json.dumps(entries, sort_keys=True).encode())


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path | str) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def jsonl_bytes(records: Iterable[dict[str, Any]]) -> bytes:
    """Deterministic UTF-8 JSONL: keys in given order, one record per line."""
    return ''.join(json.dumps(r, ensure_ascii=False, separators=(',', ':')) + '\n' for r in records).encode()


def csv_bytes(header: list[str], rows: Iterable[list[Any]]) -> bytes:
    """UTF-8 with BOM (Excel-readable), ``\\n`` line ends, ``None`` as empty cell."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator='\n')
    w.writerow(header)
    for row in rows:
        w.writerow(['' if v is None else v for v in row])
    return b'\xef\xbb\xbf' + buf.getvalue().encode()


def layout_source(where: dict[str, Any]) -> dict[str, Any]:
    """Manifest ``source`` fields naming where the package belongs (from ``storage_layout.resolve``)."""
    return {'final_local_dir': Path(where['local_dir']).as_posix(), 'final_cloud_dir': where['cloud_dir'],
            'domain': where['domain'], 'subdomain': where['subdomain'], 'catalog_label': where['label'],
            'naming_schema': 'skilldep.storage-naming/v1', 'naming_snapshot': where['naming_path'],
            'naming_snapshot_sha256': where['naming_sha256']}


def _new_manifest(material_id: str, files: dict[str, bytes], *, records: dict[str, int], scope: dict[str, Any],
                  status: str, source: dict[str, Any], pending: list[str] | None,
                  extra: dict[str, Any] | None, native: dict[str, str] | None = None) -> dict[str, Any]:
    if status not in ('finalized', 'partial'):
        raise ValueError(status)
    native = native or {}
    for required in ('provenance.json',) + (('schema.json',) if records else ()):
        if required not in files:
            raise ValueError(f'missing {required}')
    for rel in files:
        package_path(rel)
    if set(records) - set(files):
        raise ValueError(f'records for unknown files {sorted(set(records) - set(files))}')
    if any(not isinstance(n, int) or n < 0 for n in records.values()):
        raise ValueError('record counts must be non-negative integers')
    if set(native) - set(files) or set(native) & set(records):
        raise ValueError(f'native files must be package files without record counts: {sorted(native)}')
    unusable = {r: why for r, k in native.items() if (why := native_problem(k, files[r]))}
    if unusable:
        raise ValueError(f'not usable native deliverables: {unusable}')
    if status == 'finalized' and not native and not any(
            r.startswith('data/') and n > 0 and files[r] for r, n in records.items()):
        raise ValueError('finalized package needs a native deliverable or a non-empty data/ file with records')
    entries = [{'path': p, 'bytes': len(b), 'sha256': sha256_bytes(b), 'records': records.get(p)}
               | ({'kind': native[p]} if p in native else {}) for p, b in sorted(files.items())]
    fingerprint = _fingerprint(entries)
    manifest = {
        'schema': MANIFEST_SCHEMA, 'material_id': material_id, 'status': status,
        'finalized_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'content_fingerprint': fingerprint, 'scope': scope, 'source': source,
        'records_total': sum(records.values()), 'files': entries, 'pending': pending or [],
    }
    if extra:
        if set(extra) & set(_GENERATED_KEYS):
            raise ValueError(f'extra manifest keys clash {sorted(set(extra) & set(_GENERATED_KEYS))}')
        manifest.update(extra)
    return manifest


def shell_layers(paths: Iterable[str], root: str) -> list[str]:
    """Names of the single-child wrapper directories directly under ``root`` (e.g. ``data/``).

    A layer is a shell while every path below it shares the same first directory and no file
    sits at that level (store item names, "您拍的资料在这里", share names...); peeling stops at
    the first level with several children or a file.  ``root`` itself is never a layer."""
    under = [p[len(root):] for p in paths if p.startswith(root)]
    layers: list[str] = []
    while under and all('/' in p for p in under) and len({p.split('/', 1)[0] for p in under}) == 1:
        layers.append(under[0].split('/', 1)[0])
        under = [p.split('/', 1)[1] for p in under]
    return layers


def shell_renames(paths: Iterable[str], roots: Iterable[str] = SHELL_ROOTS) -> tuple[dict[str, str], list[dict]]:
    """``({old: new}, stripped)`` peeling ``shell_layers`` off every root; paths outside the roots stay.

    ``stripped`` lists ``{root, removed_prefix, layers}`` per root that had shells.  Raises
    ``ValueError`` when a new path would clash with another package path."""
    paths = list(paths)
    renames: dict[str, str] = {}
    stripped = []
    for root in roots:
        layers = shell_layers(paths, root)
        if not layers:
            continue
        prefix = root + ''.join(f'{name}/' for name in layers)
        renames.update({p: root + p[len(prefix):] for p in paths if p.startswith(prefix)})
        stripped.append({'root': root, 'removed_prefix': prefix, 'layers': layers})
    final = [renames.get(p, p) for p in paths]
    if len(set(final)) != len(final):
        raise ValueError('stripping shell directories would make package paths clash')
    return renames, stripped


def _rewrite_shell_refs(value: Any, stripped: list[dict]) -> Any:
    if isinstance(value, dict):
        return {k: _rewrite_shell_refs(v, stripped) for k, v in value.items()}
    if isinstance(value, list):
        return [_rewrite_shell_refs(v, stripped) for v in value]
    if isinstance(value, str):
        for s in stripped:  # package-relative ("data/A/B/x") or root-relative ("A/B/x") references
            if value.startswith(s['removed_prefix']):
                return s['root'] + value[len(s['removed_prefix']):]
            inner = s['removed_prefix'][len(s['root']):]
            if s['root'] == 'data/' and value.startswith(inner):
                return value[len(inner):]
    return value


def record_shell_strip(provenance: bytes, stripped: list[dict]) -> bytes:
    """``provenance.json`` bytes noting the stripped shell layers; path references inside are remapped."""
    prov = json.loads(provenance)
    if not isinstance(prov, dict):
        raise ValueError('provenance.json must be a JSON object to record shell stripping')
    prov = _rewrite_shell_refs(prov, stripped)
    note = 'shell directories stripped (bytes, inner hierarchy and file names unchanged): ' + '; '.join(
        f'{s["removed_prefix"]} -> {s["root"]}' for s in stripped)
    old = prov.get('transformations')
    if isinstance(old, list):
        prov['transformations'] = [*old, note]
    elif old and old != 'none':  # earlier text described the pre-strip layout; keep it labelled as such
        prov['transformations'] = f'{note} (before stripping: {old})'
    else:
        prov['transformations'] = note
    prov['shell_dirs_stripped'] = [*prov.get('shell_dirs_stripped', []), *stripped]
    return (json.dumps(prov, ensure_ascii=False, indent=1) + '\n').encode()


def _strip_shell_files(files: dict[str, bytes], records: dict[str, int], native: dict[str, str] | None,
                       ) -> tuple[dict[str, bytes], dict[str, int], dict[str, str] | None, dict[str, str]]:
    for rel in files:
        package_path(rel)  # before peeling, so "data/../x" cannot become a valid "data/x"
    renames, stripped = shell_renames(files)
    if not stripped:
        return files, records, native, {}
    if 'provenance.json' not in files:
        raise ValueError('missing provenance.json')
    files = {renames.get(p, p): b for p, b in files.items()}
    files['provenance.json'] = record_shell_strip(files['provenance.json'], stripped)
    records = {renames.get(p, p): n for p, n in records.items()}
    native = {renames.get(p, p): k for p, k in native.items()} if native else native
    return files, records, native, renames


def write_package(target: Path, material_id: str, files: dict[str, bytes], *,
                  records: dict[str, int], scope: dict[str, Any], status: str,
                  source: dict[str, Any], pending: list[str] | None = None,
                  extra: dict[str, Any] | None = None, native: dict[str, str] | None = None,
                  strip_shells: bool = True) -> dict[str, Any]:
    """Atomically create ``target`` with ``files`` (+ generated manifest.json).

    ``files`` maps package-relative POSIX paths to bytes and must include
    ``provenance.json`` (plus ``schema.json`` when ``records`` is non-empty).
    ``native`` maps unchanged source files to a ``NATIVE_KINDS`` kind; ``records``
    maps derived table paths to real record counts and may be ``{}``.  ``extra``
    adds non-generated top-level manifest keys (e.g. ``data_quality``).  By default
    single-child shell directories under ``SHELL_ROOTS`` are peeled off (``shell_renames``)
    and recorded in ``provenance.json``.  Only ``is_deliverable`` paths are accepted: ``originals/``
    and other process directories raise ``ValueError``.
    Returns ``{status, path, manifest_sha256, fingerprint}``."""
    ensure_not_accepted(target, material_id)
    if strip_shells:
        files, records, native, _ = _strip_shell_files(files, records, native)
    if notes := sorted(r for r in files if is_password_note(r)):
        raise ValueError(f'password notes are not deliverable, unpack the archive instead: {notes[:5]}')
    if extras := sorted(r for r in files if not is_deliverable(r)):
        raise ValueError(f'not deliverable package paths (move material content into data/, delete non-material files): {extras[:5]}')
    manifest = _new_manifest(material_id, files, records=records, scope=scope, status=status, source=source,
                             pending=pending, extra=extra, native=native)
    fingerprint = manifest['content_fingerprint']
    target = Path(target)
    if target.exists():  # never touched: unchanged only when it re-verifies with the same content
        check = verify_package(target)
        if check['status'] != 'verified':
            return {**check, 'fingerprint': fingerprint, 'existing_fingerprint': check.get('fingerprint')}
        same = check['fingerprint'] == fingerprint
        return {'status': 'unchanged' if same else 'conflict', 'path': str(target),
                'fingerprint': fingerprint, 'existing_fingerprint': check['fingerprint']}
    tmp = target.parent / f'.tmp-{material_id}'
    if tmp.exists():
        return {'status': 'conflict', 'path': str(target), 'reason': f'leftover {tmp}'}
    tmp.mkdir(parents=True)
    for rel, data in files.items():
        p = _inside(tmp, rel)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    mbytes = (json.dumps(manifest, ensure_ascii=False, indent=1) + '\n').encode()
    (tmp / 'manifest.json').write_bytes(mbytes)
    os.replace(tmp, target)
    return verify_package(target) | {'manifest_sha256': sha256_bytes(mbytes)}


def revise_manifest(target: Path, updates: dict[str, Any], *, reason: str) -> dict[str, Any]:
    """Write manifest revision N+1 of an existing, verified package (data files untouched).

    The previous manifest is kept verbatim as ``manifest-history/r<N>-<sha>.json``
    (never overwritten); ``files``/``content_fingerprint`` cannot be changed here.
    Returns ``{status, revision, manifest_sha256, previous_manifest_sha256}``."""
    ensure_not_accepted(target)
    target = Path(target)
    check = verify_package(target)
    if check['status'] != 'verified':
        raise ValueError(f'package not verified: {check["bad"]}')
    if {'files', 'content_fingerprint', 'material_id'} & set(updates):
        raise ValueError('data identity fields cannot be revised')
    old_bytes = (target / 'manifest.json').read_bytes()
    old = json.loads(old_bytes)
    rev = int(old.get('manifest_revision', 1))
    old_sha = sha256_bytes(old_bytes)
    hist = target / 'manifest-history' / f'r{rev}-{old_sha}.json'
    if hist.exists():
        if hist.read_bytes() != old_bytes:
            raise ValueError(f'history conflict {hist}')
    else:
        hist.parent.mkdir(exist_ok=True)
        hist.write_bytes(old_bytes)
    new = {**old, **updates, 'manifest_revision': rev + 1, 'previous_manifest_sha256': old_sha,
           'revision_reason': reason, 'revised_at': datetime.now(timezone.utc).isoformat(timespec='seconds')}
    data = (json.dumps(new, ensure_ascii=False, indent=1) + '\n').encode()
    tmp = target / '.manifest.json.tmp'
    tmp.write_bytes(data)
    os.replace(tmp, target / 'manifest.json')
    return {'status': 'revised', 'revision': rev + 1, 'manifest_sha256': sha256_bytes(data),
            'previous_manifest_sha256': old_sha, 'history': hist.as_posix()}


def _unlisted(target: Path, entries: list[dict[str, Any]]) -> list[str]:
    listed = {e['path'] for e in entries}
    out = []
    for path in sorted(target.rglob('*')):
        rel = path.relative_to(target).as_posix()
        if path.is_file() and rel != 'manifest.json' and not rel.startswith('manifest-history/') and rel not in listed:
            out.append(rel)
    return out


def _prune_empty_dirs(target: Path, rels: Iterable[str]) -> list[str]:
    """Best-effort ``rmdir`` of now-empty ancestors of ``rels`` strictly beneath ``target/data``.

    Never follows or removes symlinks/junctions, never touches ``data`` itself or a non-empty
    directory (``os.rmdir`` refuses), and stops climbing at the first directory it cannot remove."""
    data = target / 'data'
    if data.is_symlink() or data.is_junction() or not data.is_dir():
        return []
    data_real = data.resolve()
    pruned = []
    for rel in sorted(set(rels), key=lambda r: -r.count('/')):
        d = (target / package_path(rel)).parent
        while d != data and d.is_relative_to(data):
            if d.is_symlink() or d.is_junction() or d.resolve() != data_real / d.relative_to(data):
                break
            try:
                os.rmdir(d)
            except OSError:
                break
            pruned.append(d.relative_to(target).as_posix())
            d = d.parent
    return sorted(pruned)


def rewrite_package(target: Path, files: dict[str, bytes], *, records: dict[str, int], scope: dict[str, Any],
                    status: str, source: dict[str, Any], reason: str, backup_dir: Path,
                    pending: list[str] | None = None, extra: dict[str, Any] | None = None,
                    preserve: Iterable[str] = (), native: dict[str, str] | None = None,
                    strip_shells: bool = True) -> dict[str, Any]:
    """Replace the file set of an existing, verified package in place (stable path and ID).

    Every old file that changes or leaves the package, plus the old manifest, is first copied to
    ``backup_dir/r<N>-<sha12>/`` (outside the package) and re-hashed; then new files are written
    atomically, the old manifest is kept as ``manifest-history/r<N>-<sha>.json``, manifest revision
    N+1 is written and dropped files are unlinked; after the rewritten package verifies, directories
    under ``data/`` emptied by the drop are removed (``pruned``).  Any error restores the old package
    from the backup and removes directories emptied by undoing new files.  ``preserve`` lists paths whose bytes must stay identical; ``native`` as in
    ``write_package`` (re-declaring kept originals as native does not touch their bytes).  Same fingerprint ->
    ``unchanged`` (re-run is a no-op); ``strip_shells`` as in ``write_package`` (``preserve`` names
    pre-strip paths).  Returns ``{status, kept, written, removed, backup, ...}``."""
    ensure_not_accepted(target)
    renames: dict[str, str] = {}
    if strip_shells:
        files, records, native, renames = _strip_shell_files(files, records, native)
    target = Path(target)
    check = verify_package(target)
    if check['status'] != 'verified':
        raise ValueError(f'package not verified: {check["bad"] or check["reason"]}')
    old_bytes = (target / 'manifest.json').read_bytes()
    old = json.loads(old_bytes)
    new = _new_manifest(old['material_id'], files, records=records, scope=scope, status=status, source=source,
                        pending=pending, extra=extra, native=native)
    old_entries = {e['path']: e for e in old['files']}
    new_entries = {e['path']: e for e in new['files']}
    for rel in preserve:
        new_sha = new_entries.get(renames.get(rel, rel), {}).get('sha256')
        if rel not in old_entries or old_entries[rel]['sha256'] != new_sha:
            raise ValueError(f'preserved file would change: {rel}')
    unlisted = _unlisted(target, old['files'])
    if new['content_fingerprint'] == old['content_fingerprint']:
        return {'status': 'unchanged', 'path': str(target), 'fingerprint': old['content_fingerprint'],
                'manifest_sha256': sha256_bytes(old_bytes), 'unlisted': unlisted}
    if unlisted:
        raise ValueError(f'unlisted files in package (another writer?): {unlisted}')
    backup_root = Path(backup_dir).resolve()
    if backup_root.is_relative_to(target.resolve()):
        raise ValueError('backup_dir must be outside the package')
    kept = sorted(p for p, e in new_entries.items() if old_entries.get(p, {}).get('sha256') == e['sha256'])
    written = sorted(set(new_entries) - set(kept))
    removed = sorted(set(old_entries) - set(new_entries))
    rev = int(old.get('manifest_revision', 1))
    old_sha = sha256_bytes(old_bytes)
    backup = backup_root / f'r{rev}-{old_sha[:12]}'
    saved = {'manifest.json': (old_sha, len(old_bytes))} | {
        p: (old_entries[p]['sha256'], old_entries[p]['bytes']) for p in sorted(set(written + removed) & set(old_entries))}
    for rel, (sha, _) in saved.items():
        dst = backup / rel
        if not (dst.is_file() and sha256_file(dst) == sha):
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(target / rel, dst)
        if sha256_file(dst) != sha:
            raise ValueError(f'backup copy mismatch: {dst}')
    new.update(manifest_revision=rev + 1, previous_manifest_sha256=old_sha, revision_reason=reason,
               revised_at=datetime.now(timezone.utc).isoformat(timespec='seconds'))
    if 'finalized_at' in old:
        new['finalized_at'] = old['finalized_at']
    mbytes = (json.dumps(new, ensure_ascii=False, indent=1) + '\n').encode()
    hist = target / 'manifest-history' / f'r{rev}-{old_sha}.json'
    hist_created = not hist.exists()
    if not hist_created and hist.read_bytes() != old_bytes:
        raise ValueError(f'history conflict {hist}')
    try:
        if hist_created:
            hist.parent.mkdir(exist_ok=True)
            hist.write_bytes(old_bytes)
        for rel in written:
            dst = _inside(target, rel)
            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp = dst.with_name(f'.{dst.name}.rewrite-tmp')
            tmp.write_bytes(files[rel])
            os.replace(tmp, dst)
        tmp = target / '.manifest.json.tmp'
        tmp.write_bytes(mbytes)
        os.replace(tmp, target / 'manifest.json')
        for rel in removed:
            _inside(target, rel).unlink()
        after = verify_package(target)
        if after['status'] != 'verified' or _unlisted(target, new['files']):
            raise ValueError(f'rewritten package does not verify: {after}')
    except BaseException:
        for rel in written:
            if rel not in old_entries:
                _inside(target, rel).unlink(missing_ok=True)
            tmp = _inside(target, rel).with_name(f'.{Path(rel).name}.rewrite-tmp')
            tmp.unlink(missing_ok=True)
        (target / '.manifest.json.tmp').unlink(missing_ok=True)
        for rel, (sha, size) in saved.items():
            dst = target / rel
            if not (dst.is_file() and dst.stat().st_size == size and sha256_file(dst) == sha):
                shutil.copyfile(backup / rel, dst)
        if hist_created:
            hist.unlink(missing_ok=True)
        _prune_empty_dirs(target, [rel for rel in written if rel not in old_entries])
        raise
    pruned = _prune_empty_dirs(target, removed)
    return {'status': 'rewritten', 'path': str(target), 'revision': rev + 1, 'fingerprint': new['content_fingerprint'],
            'previous_fingerprint': old['content_fingerprint'], 'manifest_sha256': sha256_bytes(mbytes),
            'previous_manifest_sha256': old_sha, 'kept': kept, 'written': written, 'removed': removed,
            'pruned': pruned, 'backup': backup.as_posix(), 'history': hist.as_posix()}


def strip_package_shells(target: Path, *, reason: str, roots: Iterable[str] = SHELL_ROOTS) -> dict[str, Any]:
    """Peel shell directories off an existing, verified package in place by renaming (no byte copies).

    The innermost layer's children are moved up to their root, the emptied shell directories are
    removed, ``provenance.json`` records the removed prefixes (``record_shell_strip``) and manifest
    revision N+1 lists the new paths; the old manifest and provenance are kept under
    ``manifest-history/``.  Refuses (``ValueError``) on unlisted files, extra entries inside a shell
    layer or clashing names; any error during the moves undoes them.  Re-run is ``unchanged``."""
    ensure_not_accepted(target)
    target = Path(target)
    check = verify_package(target)
    if check['status'] != 'verified':
        raise ValueError(f'package not verified: {check["bad"] or check["reason"]}')
    old_bytes = (target / 'manifest.json').read_bytes()
    old = json.loads(old_bytes)
    if unlisted := _unlisted(target, old['files']):
        raise ValueError(f'unlisted files in package: {unlisted[:5]}')
    renames, stripped = shell_renames([e['path'] for e in old['files']], roots)
    if not stripped:
        return {'status': 'unchanged', 'path': str(target), 'stripped': []}
    for s in stripped:
        d = target / s['root']
        for name in s['layers']:
            entries = os.listdir(d)
            if entries != [name] or (d / name).is_symlink() or (d / name).is_junction():
                raise ValueError(f'shell layer {d} is not a plain single-child directory: {entries[:5]}')
            d = d / name
    if 'provenance.json' not in {e['path'] for e in old['files']}:
        raise ValueError('missing provenance.json')
    old_prov = (target / 'provenance.json').read_bytes()
    new_prov = record_shell_strip(old_prov, stripped)
    entries = []
    for e in old['files']:
        e = {**e, 'path': renames.get(e['path'], e['path'])}
        if e['path'] == 'provenance.json':
            e.update(bytes=len(new_prov), sha256=sha256_bytes(new_prov))
        entries.append(e)
    entries.sort(key=lambda e: e['path'])
    rev = int(old.get('manifest_revision', 1))
    old_sha = sha256_bytes(old_bytes)
    new = {**old, 'files': entries, 'content_fingerprint': _fingerprint(entries), 'manifest_revision': rev + 1,
           'previous_manifest_sha256': old_sha, 'revision_reason': reason,
           'revised_at': datetime.now(timezone.utc).isoformat(timespec='seconds')}
    mbytes = (json.dumps(new, ensure_ascii=False, indent=1) + '\n').encode()
    hist = target / 'manifest-history' / f'r{rev}-{old_sha}.json'
    prov_hist = target / 'manifest-history' / f'r{rev}-provenance-{sha256_bytes(old_prov)}.json'
    created = [h for h in (hist, prov_hist) if not h.exists()]
    for h, data in ((hist, old_bytes), (prov_hist, old_prov)):
        if h not in created and h.read_bytes() != data:
            raise ValueError(f'history conflict {h}')
    moves: list[tuple[Path, Path]] = []  # done renames, undone in reverse on error
    removed_dirs: list[Path] = []
    try:
        for h, data in ((hist, old_bytes), (prov_hist, old_prov)):
            if h in created:
                h.parent.mkdir(exist_ok=True)
                h.write_bytes(data)
        for s in stripped:
            root = target / s['root']
            parked = root / f'.shell-strip-{old["material_id"]}'
            if parked.exists():
                raise ValueError(f'leftover {parked}')
            os.rename(root / s['layers'][0], parked)
            moves.append((root / s['layers'][0], parked))
            inner = parked.joinpath(*s['layers'][1:])
            for child in sorted(os.listdir(inner)):
                if (root / child).exists():
                    raise ValueError(f'name clash after stripping: {root / child}')
                os.rename(inner / child, root / child)
                moves.append((inner / child, root / child))
            for d in [inner, *inner.parents]:
                if d == root:
                    break
                os.rmdir(d)
                removed_dirs.append(d)
        tmp = target / '.provenance.json.tmp'
        tmp.write_bytes(new_prov)
        os.replace(tmp, target / 'provenance.json')
        tmp = target / '.manifest.json.tmp'
        tmp.write_bytes(mbytes)
        os.replace(tmp, target / 'manifest.json')
        after = verify_package(target)
        if after['status'] != 'verified' or _unlisted(target, entries):
            raise ValueError(f'stripped package does not verify: {after}')
    except BaseException:
        for d in reversed(removed_dirs):
            d.mkdir(exist_ok=True)
        for src, dst in reversed(moves):
            os.rename(dst, src)
        for name, data in (('provenance.json', old_prov), ('manifest.json', old_bytes)):
            (target / f'.{name}.tmp').unlink(missing_ok=True)
            if (target / name).read_bytes() != data:
                (target / name).write_bytes(data)
        for h in created:
            h.unlink(missing_ok=True)
        raise
    return {'status': 'stripped', 'path': str(target), 'revision': rev + 1, 'stripped': stripped,
            'files': len(entries), 'fingerprint': new['content_fingerprint'],
            'previous_fingerprint': old['content_fingerprint'], 'manifest_sha256': sha256_bytes(mbytes),
            'previous_manifest_sha256': old_sha, 'history': hist.as_posix()}


def unpack_encrypted_archives(target: Path, passwords: dict[str, str], *, reason: str,
                              write: dict[str, bytes | Callable[[list[dict]], bytes]] | None = None,
                              nested_passwords: Iterable[str] = ()) -> dict[str, Any]:
    """Replace password-protected archives of an existing, verified package by their contents, in place.

    ``passwords`` maps archive package paths to their passwords.  Each archive is extracted with 7z
    into ``.unpack-<id>`` beside the package (same volume, outside it); its single top-level directory
    -- or the whole extraction, named after the archive stem -- is renamed next to the archive.  Hidden
    entries (``.DS_Store``, ``.git``...), ``__MACOSX`` and password notes inside the extraction are
    dropped.  Encrypted archives nested inside are unpacked in place the same way, trying the outer
    password, ``nested_passwords`` and passwords stated by notes found inside; those no password opens
    move to ``evidence/unopened-encrypted/<their package path>`` and are listed as ``unopened``.
    Then the archives and every password note of the package are deleted.  ``write`` replaces top-level
    notes (``说明.md``/``README.md``); a callable value is called with the ``archives_unpacked`` records
    once everything is extracted (archives and notes not yet deleted) and returns the bytes.
    ``provenance.json`` records ``archives_unpacked`` (passwords are not stored); old manifest and
    provenance go to ``manifest-history/`` and revision N+1 is written.  Kept files are only
    size-checked afterwards.  Any error before the deletions undoes the renames and restores
    manifest/provenance/notes."""
    ensure_not_accepted(target)
    target = Path(target)
    write = write or {}
    if bad := sorted(set(write) - {'说明.md', 'README.md'}):
        raise ValueError(f'write only replaces top-level notes: {bad}')
    check = verify_package(target)
    if check['status'] != 'verified':
        raise ValueError(f'package not verified: {check["bad"] or check["reason"]}')
    old_bytes = (target / 'manifest.json').read_bytes()
    old = json.loads(old_bytes)
    if unlisted := _unlisted(target, old['files']):
        raise ValueError(f'unlisted files in package: {unlisted[:5]}')
    old_entries = {e['path']: e for e in old['files']}
    if missing := sorted((set(passwords) | set(write) | {'provenance.json'}) - set(old_entries)):
        raise ValueError(f'not in package: {missing}')
    if not passwords or not all(r.lower().endswith(ARCHIVE_SUFFIXES) for r in passwords):
        raise ValueError(f'not archives: {sorted(passwords)}')
    seven = shutil.which('7z')
    if not seven:
        raise ValueError('7z not found')
    staging = target.parent / f'.unpack-{old["material_id"]}'
    if staging.exists():
        raise ValueError(f'leftover {staging}')
    old_prov = (target / 'provenance.json').read_bytes()
    prov = json.loads(old_prov)
    if not isinstance(prov, dict):
        raise ValueError('provenance.json must be a JSON object')
    rev = int(old.get('manifest_revision', 1))
    old_sha = sha256_bytes(old_bytes)
    hist = target / 'manifest-history' / f'r{rev}-{old_sha}.json'
    prov_hist = target / 'manifest-history' / f'r{rev}-provenance-{sha256_bytes(old_prov)}.json'
    created = [h for h in (hist, prov_hist) if not h.exists()]
    for h, data in ((hist, old_bytes), (prov_hist, old_prov)):
        if h not in created and h.read_bytes() != data:
            raise ValueError(f'history conflict {h}')
    restore = {'provenance.json': old_prov, 'manifest.json': old_bytes} | {
        rel: (target / rel).read_bytes() for rel in write}
    moves: list[tuple[Path, Path]] = []
    made_dirs: list[Path] = []
    unpacked, new_entries = [], []
    try:
        staging.mkdir()
        for i, (rel, password) in enumerate(sorted(passwords.items())):
            out = staging / str(i)
            run = subprocess.run([seven, 'x', '-y', f'-p{password}', f'-o{out}', str(_inside(target, rel))],
                                 capture_output=True, stdin=subprocess.DEVNULL, encoding='utf-8', errors='replace')
            if run.returncode:
                raise ValueError(f'7z failed on {rel}: {(run.stderr or run.stdout)[-300:]}')
            dropped, found = _clean_extraction(out)
            children = os.listdir(out)
            src = out / children[0] if len(children) == 1 and (out / children[0]).is_dir() else out
            dst = _inside(target, rel).parent / (src.name if src != out else PurePosixPath(rel).stem)
            if dst.exists():
                raise ValueError(f'name clash: {dst}')
            scratch = staging / f'{i}-nested'
            scratch.mkdir()
            nested, stuck = _unpack_nested(src, scratch, seven,
                                           list(dict.fromkeys([password, *nested_passwords, *found])))
            shutil.rmtree(scratch)
            files = sorted(p for p in src.rglob('*') if p.is_file() and p not in stuck)
            dst_rel = dst.relative_to(target.resolve()).as_posix()
            entries = [{'path': package_path(f'{dst_rel}/{p.relative_to(src).as_posix()}'), 'bytes': p.stat().st_size,
                        'sha256': sha256_file(p), 'records': None} for p in files]
            root = target.resolve()
            unopened = [(p, root / UNOPENED_DIR / dst_rel / p.relative_to(src)) for p in stuck]
            if clash := [ev for _, ev in unopened if ev.exists()]:
                raise ValueError(f'name clash: {clash[:3]}')
            ev_entries = [{'path': package_path(ev.relative_to(root).as_posix()), 'bytes': p.stat().st_size,
                           'sha256': sha256_file(p), 'records': None} for p, ev in unopened]
            for p, ev in unopened:
                for d in reversed([ev.parent, *ev.parent.parents]):
                    if not d.exists():
                        d.mkdir()
                        made_dirs.append(d)
                os.rename(p, ev)
                moves.append((p, ev))
            os.rename(src, dst)
            moves.append((src, dst))
            new_entries += entries + ev_entries
            unpacked.append({'archive': rel, 'sha256': old_entries[rel]['sha256'], 'bytes': old_entries[rel]['bytes'],
                             'password_protected': True, 'extracted_to': dst_rel + '/', 'files': len(entries),
                             'bytes_extracted': sum(e['bytes'] for e in entries), 'dropped_entries': dropped,
                             'nested_unpacked': [n | {'archive': f'{dst_rel}/{n["archive"]}',
                                                      'extracted_to': f'{dst_rel}/{n["extracted_to"]}'}
                                                 for n in nested],
                             'nested_unopened': [e['path'] for e in ev_entries]})
        drop = set(passwords) | {r for r in old_entries if is_password_note(r)}
        note = ('password-protected archives unpacked in place, archives and password notes removed: '
                + '; '.join(f'{u["archive"]} -> {u["extracted_to"]}' for u in unpacked))
        olds = prov.get('transformations')
        prov['transformations'] = [*olds, note] if isinstance(olds, list) else (
            f'{note} (before: {olds})' if olds and olds != 'none' else note)
        prov['archives_unpacked'] = [*prov.get('archives_unpacked', []), *unpacked]
        prov['password_notes_removed'] = sorted(r for r in drop if r not in passwords)
        changed = {'provenance.json': (json.dumps(prov, ensure_ascii=False, indent=1) + '\n').encode()} | {
            k: v(unpacked) if callable(v) else v for k, v in write.items()}
        entries = [e | {'bytes': len(changed[e['path']]), 'sha256': sha256_bytes(changed[e['path']])}
                   if e['path'] in changed else e for e in old['files'] if e['path'] not in drop]
        entries = sorted(entries + new_entries, key=lambda e: e['path'])
        new = {**old, 'files': entries, 'content_fingerprint': _fingerprint(entries), 'manifest_revision': rev + 1,
               'previous_manifest_sha256': old_sha, 'revision_reason': reason,
               'revised_at': datetime.now(timezone.utc).isoformat(timespec='seconds')}
        mbytes = (json.dumps(new, ensure_ascii=False, indent=1) + '\n').encode()
        for h, data in ((hist, old_bytes), (prov_hist, old_prov)):
            if h in created:
                h.parent.mkdir(exist_ok=True)
                h.write_bytes(data)
        for rel, data in (changed | {'manifest.json': mbytes}).items():
            tmp = target / f'.{rel}.tmp'
            tmp.write_bytes(data)
            os.replace(tmp, target / rel)
    except BaseException:
        for src, dst in reversed(moves):
            os.rename(dst, src)
        for d in reversed(made_dirs):
            d.rmdir()
        for rel, data in restore.items():
            (target / f'.{rel}.tmp').unlink(missing_ok=True)
            if (target / rel).read_bytes() != data:
                (target / rel).write_bytes(data)
        for h in created:
            h.unlink(missing_ok=True)
        if staging.exists():
            shutil.rmtree(staging)
        raise
    shutil.rmtree(staging)
    for rel in sorted(drop):
        _inside(target, rel).unlink()
    _prune_empty_dirs(target, drop)
    bad = [e['path'] for e in entries if not (target / e['path']).is_file()
           or (target / e['path']).stat().st_size != e['bytes']] + _unlisted(target, entries)
    return {'status': 'corrupt' if bad else 'unpacked', 'bad': bad, 'path': str(target), 'revision': rev + 1,
            'unpacked': unpacked, 'removed': sorted(drop), 'files': len(entries),
            'unopened': [p for u in unpacked for p in u['nested_unopened']],
            'fingerprint': new['content_fingerprint'], 'previous_fingerprint': old['content_fingerprint'],
            'manifest_sha256': sha256_bytes(mbytes), 'previous_manifest_sha256': old_sha, 'history': hist.as_posix()}


def promote_legacy_originals(target: Path) -> dict[str, Any]:
    """Repair a legacy native-only package with no data/ by one directory rename.

    Only explicitly declared native files qualify; no content is guessed or
    reclassified. Hashes are checked before and after, relative structure and
    original bytes stay intact. Accepted packages are protected. Manifest history
    is retained and failures restore both the directory and the old manifest.
    """
    target = Path(target)
    ensure_not_accepted(target)
    old_bytes = (target / 'manifest.json').read_bytes()
    old = json.loads(old_bytes)
    if (target / 'data').exists():
        raise ValueError('data/ already exists; explicit repair required')
    originals = [e for e in old['files'] if e['path'].startswith('originals/')]
    if not originals or any(not e.get('kind') for e in originals):
        raise ValueError('Legacy originals are not all declared native deliverables')
    check = verify_package(target)
    if check['status'] != 'verified':
        raise ValueError(f'Legacy package failed verification: {check}')
    entries = [{**e, 'path': 'data/' + e['path'][len('originals/'):]} if e['path'].startswith('originals/') else e
               for e in old['files']]
    new = {**old, 'files': entries, 'content_fingerprint': _fingerprint(entries),
           'revision': old.get('revision', 0) + 1,
           'revised_at': datetime.now(timezone.utc).isoformat(timespec='seconds')}
    history = target / 'manifest-history'
    history.mkdir(exist_ok=True)
    (history / f'legacy-originals-{sha256_bytes(old_bytes)[:16]}.json').write_bytes(old_bytes)
    (target / 'originals').rename(target / 'data')
    try:
        tmp = target / 'manifest.json.tmp'
        tmp.write_text(json.dumps(new, ensure_ascii=False, indent=1), encoding='utf-8')
        tmp.replace(target / 'manifest.json')
        result = verify_package(target)
        if result['status'] != 'verified':
            raise ValueError(f'Promoted package failed verification: {result}')
        return {**result, 'promoted_files': len(originals)}
    except BaseException:
        (target / 'data').rename(target / 'originals')
        (target / 'manifest.json').write_bytes(old_bytes)
        raise


def verify_package(target: Path) -> dict[str, Any]:
    """Re-read a package from disk (read-only).

    ``verified`` needs a complete manifest whose fingerprint matches its file list
    and every listed file inside the package with the recorded bytes/SHA-256;
    anything else is ``corrupt`` with the offending paths/reason."""
    target = Path(target)
    try:
        manifest = json.loads((target / 'manifest.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {'status': 'corrupt', 'path': str(target), 'bad': ['manifest.json'], 'reason': 'manifest_unreadable'}
    missing = [k for k in MANIFEST_KEYS if k not in manifest]
    if missing or manifest['schema'] != MANIFEST_SCHEMA or not isinstance(manifest['files'], list):
        return {'status': 'corrupt', 'path': str(target), 'bad': ['manifest.json'], 'reason': 'manifest_incomplete',
                'missing': missing}
    entries = manifest['files']
    reason = None
    if _fingerprint(entries) != manifest['content_fingerprint']:
        reason = 'fingerprint_mismatch'
    elif manifest['records_total'] != sum(e.get('records') or 0 for e in entries):
        reason = 'records_total_mismatch'
    bad = []
    for e in entries:
        try:
            path = _inside(target, e['path'])
        except (ValueError, KeyError, TypeError):
            bad.append(str(e.get('path')) if isinstance(e, dict) else repr(e))
            continue
        if not path.is_file() or path.stat().st_size != e['bytes'] or sha256_file(path) != e['sha256']:
            bad.append(e['path'])
    ok = not bad and reason is None
    return {'status': 'verified' if ok else 'corrupt', 'path': str(target), 'bad': bad, 'reason': reason,
            'package_status': manifest['status'], 'records_total': manifest['records_total'],
            'fingerprint': manifest['content_fingerprint']}


def finalize_in_place(target: Path, material_id: str, *, write: dict[str, bytes] | None = None,
                      move: dict[str, Path | str] | None = None, records: dict[str, int] | None = None,
                      scope: dict[str, Any], status: str, source: dict[str, Any], pending: list[str] | None = None,
                      extra: dict[str, Any] | None = None, native: dict[str, str] | None = None,
                      known: dict[str, tuple[str, int]] | None = None) -> dict[str, Any]:
    """Finalize a package whose raw files already sit in (or are moved into) ``target`` -- no byte copies.

    ``known`` maps package paths to ``(sha256, bytes)`` already verified by the download manifest; those
    files are only size-checked instead of re-hashed (big packages on slow disks).  The returned
    status comes from this single pass: the manifest is not re-read file by file afterwards.

    Downloads land directly in the package (``originals/``, the in-package landing area), so big
    materials are never read and rewritten: ``move`` renames files into place (instant on the same
    volume), ``write`` adds small generated files (``provenance.json``, converted docx...).  Afterwards
    every file under ``target`` must be a listed ``is_deliverable`` path; the manifest is built by
    hashing the files on disk.  A target that already has a ``manifest.json`` is refused (use
    ``rewrite_package``).  Returns ``verify_package`` + ``manifest_sha256``."""
    target = Path(target)
    ensure_not_accepted(target, material_id)
    if (target / 'manifest.json').exists():
        raise ValueError(f'{target} already has a manifest; use rewrite_package')
    write, move, records, native = write or {}, move or {}, records or {}, native or {}
    if bad := sorted(r for r in [*write, *move] if not is_deliverable(r)):
        raise ValueError(f'not deliverable package paths: {bad[:5]}')
    if 'provenance.json' not in write and not (target / 'provenance.json').is_file():
        raise ValueError('missing provenance.json')
    if status not in ('finalized', 'partial'):
        raise ValueError(status)
    for rel, src in move.items():
        dst = _inside(target, rel)
        if Path(src).resolve() != dst:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
    for rel, data in write.items():
        dst = _inside(target, rel)
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_name(dst.name + '.tmp-write')
        tmp.write_bytes(data)
        os.replace(tmp, dst)
    on_disk = sorted(p.relative_to(target).as_posix() for p in target.rglob('*') if p.is_file())
    if stray := [r for r in on_disk if not is_deliverable(r)]:
        raise ValueError(f'files outside deliverable paths remain in {target}: {stray[:5]}')
    if locked := password_problems(target, on_disk):
        raise ValueError(f'password-protected content (use unpack_encrypted_archives): {locked[:5]}')
    if set(records) - set(on_disk) or set(native) - set(on_disk):
        raise ValueError('records/native name files that are not in the package')
    known = known or {}
    entries = []
    for rel in on_disk:
        path = target / rel
        if rel in native:
            with open(path, 'rb') as f:
                data = f.read() if native[rel] == 'html' else f.read(1 << 20)
            if why := native_problem(native[rel], data):
                raise ValueError(f'not a usable native {native[rel]}: {rel}: {why}')
        size = path.stat().st_size
        if rel in known:
            digest, expected = known[rel]
            if size != expected:
                raise ValueError(f'{rel}: {size} bytes on disk, download manifest says {expected}')
        else:
            digest = sha256_file(path)
        entries.append({'path': rel, 'bytes': size, 'sha256': digest,
                        'records': records.get(rel)} | ({'kind': native[rel]} if rel in native else {}))
    if status == 'finalized' and not native and not any(r.startswith('data/') and n > 0 for r, n in records.items()):
        raise ValueError('finalized package needs a native deliverable or a data/ file with records')
    manifest = {'schema': MANIFEST_SCHEMA, 'material_id': material_id, 'status': status,
                'finalized_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
                'content_fingerprint': _fingerprint(entries), 'scope': scope, 'source': source,
                'records_total': sum(records.values()), 'files': entries, 'pending': pending or []}
    if extra:
        if set(extra) & set(_GENERATED_KEYS):
            raise ValueError(f'extra manifest keys clash {sorted(set(extra) & set(_GENERATED_KEYS))}')
        manifest.update(extra)
    mbytes = (json.dumps(manifest, ensure_ascii=False, indent=1) + '\n').encode()
    tmp = target / 'manifest.json.tmp-write'
    tmp.write_bytes(mbytes)
    os.replace(tmp, target / 'manifest.json')
    return {'status': 'verified', 'path': str(target), 'bad': [], 'reason': None, 'package_status': status,
            'records_total': manifest['records_total'], 'fingerprint': manifest['content_fingerprint'],
            'manifest_sha256': sha256_bytes(mbytes), 'hashed': len(on_disk) - len(set(known) & set(on_disk))}


def copy_original(src: Path | str, expected_sha256: str) -> bytes:
    """Bytes of a staging file after checking its recorded SHA-256 (staging untouched)."""
    data = Path(src).read_bytes()
    if sha256_bytes(data) != expected_sha256:
        raise ValueError(f'staging file changed: {src}')
    return data


__all__ = ['NATIVE_KINDS', 'SHELL_ROOTS', 'copy_original', 'csv_bytes', 'finalize_in_place', 'jsonl_bytes', 'native_problem', 'sha256_bytes',
           'sha256_file', 'layout_source', 'package_path', 'record_shell_strip', 'revise_manifest', 'rewrite_package',
           'shell_layers', 'shell_renames', 'strip_package_shells', 'verify_package', 'write_package']

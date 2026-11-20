"""Read-only, resumable export of accepted SkillDep materials for recipients.

The acceptance snapshot and its manifest contents select the input, never a
blind directory copy. Undeclared additions stay out. Original packages are
never edited. Each exported ZIP is independent, starts at the contents of
data/, preserves meaningful subdirectories, and stays below 18 GB. Domain
folders become immutable before one official-client folder submission.

The local-job worker can be restarted with the same state directory: completed
archives and recorded submissions are reused, ambiguous submissions are never
replayed. Transmission and remote path/size verification are separate states.
"""
from __future__ import annotations

import collections
import csv
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import time
import zipfile

from filelock import FileLock

from .storage_layout import FINAL_LOCAL_ROOT, safe_name

CAP = 18_000_000_000
PAYLOAD_CAP = 17_500_000_000  # ZIP headers, names and inventories have reserved space.
COMPRESSED = {'.zip', '.rar', '.7z', '.gz', '.tgz', '.xz', '.bz2', '.png', '.jpg', '.jpeg',
              '.mp4', '.mov', '.avi', '.mpg', '.flv', '.wmv', '.mp3', '.pdf', '.docx', '.xlsx', '.pptx'}


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(tmp, path)


def read_json(path: Path):
    return json.loads(path.read_text('utf-8'))


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(8 * 1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def business_path(path: str) -> str:
    """Remove only the engineering data/ layer; never flatten src/assets/map parts."""
    parts = PurePosixPath(path).parts
    if (not path.startswith('data/') or '\\' in path or ':' in path
            or any(x in ('', '.', '..') for x in parts) or len(parts) < 2):
        raise ValueError(f'unsafe delivery path: {path!r}')
    return '/'.join(parts[1:])


def partition(files: list[dict], limit: int = PAYLOAD_CAP) -> list[list[dict]]:
    """Keep subtrees together where possible; split oversized trees by their children.

    Adjacent shapefile components sharing a stem are kept together. ZIP paths
    remain unchanged across parts so extracting a complete set restores its tree.
    """
    if any(f['bytes'] > limit for f in files):
        raise ValueError('single file exceeds independent-archive limit')
    def units(rows, depth=0):
        if sum(f['bytes'] for f in rows) <= limit:
            return [rows]
        groups = collections.defaultdict(list)
        for f in rows:
            p = PurePosixPath(f['relative_path'])
            key = p.parts[depth] if len(p.parts) > depth + 1 else p.stem
            groups[key].append(f)
        if len(groups) == 1 and all(len(PurePosixPath(f['relative_path']).parts) <= depth+1 for f in rows):
            raise ValueError('one inseparable file group exceeds archive limit')
        out = []
        for key in sorted(groups):
            out.extend(units(groups[key], depth+1))
        return out
    parts, current, size = [], [], 0
    for group in units(sorted(files, key=lambda f: f['relative_path'])):
        n = sum(f['bytes'] for f in group)
        if current and size+n > limit:
            parts.append(current); current, size = [], 0
        current.extend(group); size += n
    if current:
        parts.append(current)
    return parts


def prepare_plan(inventory: Path, snapshot: Path, out: Path, state: Path) -> dict:
    """Freeze accepted records and compare any later manifest with its accepted history.

    Renames/metadata-only changes are allowed only when the multiset of payload
    sizes and hashes is identical. Actual payload changes are held for review.
    All individual files are hash-checked again while streamed into their ZIP.
    """
    snap = read_json(snapshot)
    accepted = set(snap['accepted']['data'])
    finals = {x['material_id']: x for x in snap['finalizations']['data']['items'] if x['root'] == 'local'}
    rows, held = [], []
    for item in read_json(inventory):
        mid = item['id']
        if mid not in accepted:
            continue
        root = Path(item['path']).resolve()
        rel = root.relative_to(FINAL_LOCAL_ROOT.resolve())
        if len(rel.parts) != 3:
            raise ValueError('material outside the official three-level layout')
        raw = (root/'manifest.json').read_bytes(); current_sha = hashlib.sha256(raw).hexdigest()
        manifest = json.loads(raw)
        entries = manifest['files'] if isinstance(manifest.get('files'), list) else manifest['entries']
        expected_sha = finals[mid]['manifest_sha256']
        if current_sha != expected_sha:
            previous = None
            for f in (root/'manifest-history').glob('*.json'):
                b = f.read_bytes()
                if hashlib.sha256(b).hexdigest() == expected_sha:
                    previous = json.loads(b); break
            before = [] if previous is None else previous.get('files', previous.get('entries', []))
            if not isinstance(before, list):
                before = previous.get('entries', [])
            signature = lambda records: collections.Counter((r['bytes'], r.get('sha256')) for r in records if r['path'].startswith('data/'))
            if previous is None or signature(before) != signature(entries):
                held.append({'id': mid, 'name': item['name'], 'reason': '验收登记后正文内容发生变化，待核对'})
                continue
        selected = {f['path']: f for f in entries}
        files = []
        for f in item['visible_files']:
            if f['path'] not in selected or selected[f['path']]['sha256'] != f['sha256']:
                raise ValueError(f'{mid}: inventory no longer matches frozen manifest')
            relative = business_path(f['path']); source = root/f['path']
            # business_path rejects traversal. Avoid resolving 320k trusted
            # manifest paths through NTFS here; the accepted root is resolved
            # once, and files are checked again when opened for export.
            files.append({'relative_path': relative, 'source': str(source), 'bytes': f['bytes'], 'sha256': f['sha256']})
        for f in entries:
            p = PurePosixPath(f['path'])
            if (len(p.parts) == 1 and p.name.upper() in {'LICENSE', 'LICENSE.MD', 'LICENSE.TXT'}
                    or p.parts[0] == 'licenses'):
                source = (root/f['path']).resolve(); source.relative_to(root)
                files.append({'relative_path': '许可/'+f['path'], 'source': str(source),
                              'bytes': f['bytes'], 'sha256': f['sha256']})
        if not files:
            held.append({'id': mid, 'name': item['name'], 'reason': '没有可交付正文'}); continue
        parts = partition(files)
        basename = safe_name(item['name'])[:100]
        archives = [{'name': f'{basename}.zip' if len(parts)==1 else f'{basename}_{i+1:02d}.zip',
                     'files': group, 'input_bytes': sum(f['bytes'] for f in group)} for i, group in enumerate(parts)]
        row = {'id': mid, 'name': item['name'], 'domain': rel.parts[0],
               'relative_dir': rel.as_posix(), 'source_manifest_sha256': current_sha,
               'accepted_manifest_sha256': expected_sha, 'archives': archives}
        write_json(state/'items'/f'{mid}.json', row)
        rows.append({k: row[k] for k in ('id', 'name', 'domain', 'relative_dir')})
    plan = {'version': 1, 'created_at': time.time(), 'output': str(out.resolve()), 'state': str(state.resolve()),
            'remote_parent': '/deepauto/SkillDep', 'max_archive_bytes': CAP, 'items': rows, 'held': held,
            'unregistered_excluded': [{'material_id': 'sd-2cc4047768e3', 'path': 'data/NLMCXR_png.tgz'}]}
    write_json(state/'plan.json', plan)
    return plan


def build_archive(destination: Path, files: list[dict], description: str, progress=None,
                  receipt_path: Path | None = None) -> dict:
    """Stream once into ZIP while comparing accepted bytes and SHA-256, then CRC-test.

    No source writes or source-directory traversal occur here. Resume trusts a
    prior receipt only after the exported archive's own size/hash is rechecked.
    """
    receipt_path = receipt_path or destination.with_suffix('.zip.receipt.json')
    if destination.exists() and receipt_path.exists():
        old = read_json(receipt_path)
        if destination.stat().st_size != old['bytes'] or digest(destination) != old['sha256']:
            raise ValueError('existing exported archive changed')
        return old
    if destination.exists():
        raise FileExistsError(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(destination.parent).free < sum(f['bytes'] for f in files) + 4_000_000_000:
        raise OSError('insufficient delivery workspace disk space')
    tmp = destination.with_suffix('.zip.partial')
    if tmp.exists():
        raise FileExistsError(f'Interrupted archive needs explicit cleanup before resume: {tmp}')
    manifest = []
    with zipfile.ZipFile(tmp, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=1, allowZip64=True) as z:
        for item in files:
            source = Path(item['source'])
            if source.is_symlink() or not source.is_file():
                raise ValueError('source missing or is a link')
            before = source.stat(); h = hashlib.sha256(); size = 0
            info = zipfile.ZipInfo(item['relative_path'], date_time=(2026, 11, 7, 0, 0, 0))
            info.compress_type = zipfile.ZIP_STORED if source.suffix.lower() in COMPRESSED else zipfile.ZIP_DEFLATED
            if hasattr(info, 'compress_level'):
                info.compress_level = 1
            with source.open('rb') as src, z.open(info, 'w', force_zip64=True) as dst:
                for block in iter(lambda: src.read(8*1024*1024), b''):
                    h.update(block); size += len(block); dst.write(block)
                    if progress:
                        progress(size, item['relative_path'])
            after = source.stat()
            if (size != item['bytes'] or h.hexdigest() != item['sha256']
                    or (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns)):
                raise ValueError(f'Source differs from frozen accepted manifest: {item["relative_path"]}')
            manifest.append({'path': item['relative_path'], 'bytes': size, 'sha256': h.hexdigest()})
        z.writestr('00_交付说明.md', description)
        z.writestr('00_SHA256清单.json', json.dumps(manifest, ensure_ascii=False, indent=1))
    if tmp.stat().st_size > CAP:
        raise ValueError('archive exceeds configured upload cap')
    with zipfile.ZipFile(tmp) as z:
        if z.testzip() is not None:
            raise ValueError('archive CRC failed')
    os.replace(tmp, destination)
    receipt = {'name': destination.name, 'bytes': destination.stat().st_size, 'sha256': digest(destination),
               'files': len(files), 'source_bytes': sum(f['bytes'] for f in files)}
    write_json(receipt_path, receipt)
    return receipt


def run_delivery(context, payload: dict) -> dict:
    """Managed local job: build a whole domain, enqueue it once, then verify remotely.

    Native GUI rights are held only for the short submission, never while
    compressing or transmitting. Account/GUI contention waits and releases all
    rights. A durable ambiguous submission stops further inputs for review.
    Receipts stay in state/, outside the recipient tree.
    """
    from backend.core.baidu_netdisk.automation import NetdiskAutomation, AutomationFailure
    from backend.core.baidu_netdisk.automation_config import load_automation_config
    from backend.core.baidu_netdisk.listing import list_directory
    from backend.core.baidu_netdisk.web import owned_context
    from contextlib import contextmanager
    from types import SimpleNamespace
    import subprocess
    import sys

    state = Path(payload['state']); plan = read_json(state/'plan.json'); output = Path(plan['output'])
    service = NetdiskAutomation(load_automation_config())
    domains = collections.defaultdict(list)
    for row in plan['items']:
        domains[row['domain']].append(row)
    def weight(domain):
        return sum(a['input_bytes'] for row in domains[domain] for a in read_json(state/'items'/f'{row["id"]}.json')['archives'])
    ordered = sorted(domains, key=weight)
    status_path = state/'status.json'
    status = read_json(status_path) if status_path.exists() else {'domains': {}, 'built_materials': 0, 'built_archives': 0,
                                                              'material_ids': [], 'archive_paths': []}
    last_beat = 0.0
    def beat(message, stage='building', **extra):
        nonlocal last_beat
        status.update(message=message, stage=stage, updated_at=time.time(), **extra)
        write_json(status_path, status)
        context.heartbeat(stage=stage, message=message, progress_current=status['built_materials'],
                          progress_total=len(plan['items']), metadata={'state': str(state), 'output': str(output)})
        last_beat = time.monotonic()
    class BrowserView:
        def __init__(self, b): self.b = b
        @property
        def tab_ids(self): return self.b.tab_ids
        def new_tab(self):
            t = self.b.new_tab(); t.set.load_mode.none(); return t
    @contextmanager
    def web_context():
        with owned_context(lock_timeout=30) as owned:
            yield SimpleNamespace(browser=BrowserView(owned.browser))
    with FileLock(str(state/'run.lock'), timeout=0):
        directory_receipt = state/'remote-root.json'
        if not directory_receipt.exists() or read_json(directory_receipt).get('status') != 'completed':
            root_key = hashlib.sha256(plan['remote_parent'].encode()).hexdigest()[:16]
            r = service.ensure_directory('skilldep-delivery-root-' + root_key, plan['remote_parent'], '/', context=web_context)
            if (r.get('reason') == 'target_missing' and r.get('provider', {}).get('reason') == 'browser_lock_busy'):
                r = service.retry_directory_not_submitted('skilldep-delivery-root-' + root_key, context=web_context)
            write_json(directory_receipt, r)
            if r.get('status') != 'completed': raise RuntimeError(f'Cannot prove remote root: {r}')
        for domain in ordered:
            domain_state = status['domains'].setdefault(domain, {})
            previous_submission = domain_state.get('submission')
            if previous_submission and previous_submission['status'] in {
                    'submitted', 'already_submitted', 'remote_present', 'already_remote_present'}:
                continue
            if previous_submission and previous_submission['status'] != 'not_submitted':
                raise RuntimeError('Ambiguous prior folder submission requires review; never replay')
            exports = []
            for row in sorted(domains[domain], key=lambda x: x['relative_dir']):
                item = read_json(state/'items'/f'{row["id"]}.json')
                for i, archive in enumerate(item['archives']):
                    beat(f'{domain}：正在打包 {item["name"]}（{i+1}/{len(item["archives"])}）')
                    def progress(size, name):
                        if time.monotonic()-last_beat > 10:
                            beat(f'{domain}：{item["name"]} · {name} · {size//1048576} MB')
                    dest = output/item['relative_dir']/archive['name']
                    target_receipt = state/'archives'/row['id']/(archive['name']+'.receipt.json')
                    receipt = build_archive(dest, archive['files'],
                        f'# {item["name"]}\n\n已验收素材交付快照。素材编号：{item["id"]}。\n'
                        f'本素材共 {len(item["archives"])} 个独立 ZIP，本包 {i+1}。按需下载，解压到同一素材目录可恢复完整结构。\n'
                        '包内直接呈现业务文件，保留原文件内容和必要子目录。文件 SHA-256 见 00_SHA256清单.json。\n',
                        progress, receipt_path=target_receipt)
                    # The build receipt is engineering state, never part of the uploaded tree.
                    exports.append({'path': dest.relative_to(output/domain).as_posix(), **receipt})
                    archive_key = dest.relative_to(output).as_posix()
                    if archive_key not in status['archive_paths']: status['archive_paths'].append(archive_key)
                    status['built_archives'] = len(status['archive_paths'])
                if row['id'] not in status['material_ids']: status['material_ids'].append(row['id'])
                status['built_materials'] = len(status['material_ids'])
                beat(f'{domain}：已完成 {status["built_materials"]}/{len(plan["items"])} 份素材')
            # One compact recipient index per domain, with exact archive sizes/hashes.
            index = output/domain/'00_交付目录.csv'
            with index.open('w', encoding='utf-8-sig', newline='') as f:
                writer = csv.writer(f); writer.writerow(['文件路径', '字节数', 'SHA256', '原始文件数'])
                writer.writerows((e['path'], e['bytes'], e['sha256'], e['files']) for e in exports)
            exports.append({'path': index.name, 'name': index.name, 'bytes': index.stat().st_size, 'sha256': digest(index)})
            write_json(state/'domains'/f'{domain}.json', {'files': exports})
            # Snapshot first; never append files to a domain already submitted to the client.
            domain_state['ready'] = True; write_json(status_path, status)
            while True:
                context.raise_if_cancelled()
                lease = subprocess.run([sys.executable, 'scripts/runtime/resource_lease.py', 'acquire', '--owner', 'skilldep-delivery'],
                    capture_output=True, text=True, encoding='utf-8', creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                if lease.returncode:
                    beat('等待桌面资源空闲，打包结果已保存', 'waiting_gui'); time.sleep(30); continue
                token = json.loads(lease.stdout)['token']
                try:
                    with service.native('skilldep-delivery', lease_token=token, account_wait_seconds=30) as session:
                        r = session.client.enqueue_upload_dir(output/domain, plan['remote_parent']).to_dict()
                    break
                except AutomationFailure as exc:
                    if (exc.receipt.get('operation') == 'native_open'
                            and exc.receipt.get('error_type') in {'NativeAccountBusy', 'LeaseError'}):
                        beat('等待网盘账号资源空闲，尚未提交本领域', 'waiting_account')
                        time.sleep(10)
                        continue
                    raise
                finally:
                    subprocess.run([sys.executable, 'scripts/runtime/resource_lease.py', 'release', '--token', token],
                        capture_output=True, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0), check=True)
            domain_state['submission'] = r; write_json(status_path, status)
            if r['status'] not in {'submitted', 'already_submitted', 'remote_present', 'already_remote_present'}:
                raise RuntimeError(f'Folder upload needs review; never replay: {r}')
            beat(f'{domain} 已提交官方客户端上传队列', 'uploading')
        # Completion means all archive paths and exact sizes exist, not just empty folders.
        while True:
            pending = 0
            for domain in ordered:
                if status['domains'][domain].get('verified'): continue
                expected = read_json(state/'domains'/f'{domain}.json')['files']
                grouped = collections.defaultdict(list)
                for f in expected:
                    grouped[str(PurePosixPath(f['path']).parent)].append(f)
                matched = 0
                for parent, rows in grouped.items():
                    remote = f'{plan["remote_parent"]}/{domain}' + (f'/{parent}' if parent != '.' else '')
                    got = list_directory(remote, seed_navigation_mode='none')
                    have = {e['name']: e for e in got.get('entries', [])} if got.get('status') == 'listed' else {}
                    matched += sum(bool((e := have.get(f['name'])) and not e['is_dir'] and e['size']==f['bytes']) for f in rows)
                    beat(f'{domain} 远端核对 {matched}/{len(expected)} 个压缩包', 'verifying')
                if matched == len(expected): status['domains'][domain]['verified'] = True
                else: pending += 1
                write_json(status_path, status)
            if not pending:
                beat('全部交付压缩包上传完成，远端路径和大小核对通过', 'verified')
                return {'state': str(state), 'output': str(output), 'materials': len(plan['items']), 'held': plan['held']}
            beat(f'等待 {pending} 个领域的官方客户端传输完成，2 分钟后继续核对', 'transmitting')
            for _ in range(12):
                context.raise_if_cancelled(); time.sleep(10)

"""国内开源设计系统（sd-8c0b16140461）续采：补首轮缺的 Tencent/tdesign 仓库快照。

首轮沿用 codeload zip（``files/<owner>__<repo>.zip``，manifest.json 记 sha256）。已落盘的 zip 不再请求；
缺的仓库用 ``.part`` + Range 断点续传（首轮 IncompleteRead 即断在这里），请求间隔沿用首轮的 12 秒。
403/412/429/限流文案用 ``site_guard.trip`` 熔断并停（退出码 3）；其他网络错误只重试，不熔断。
全部仓库就位后更新 manifest.json 并登记 ``downloaded``，读回核对。

``uv run python -m backend.core.skilldep_materials.sites.design_systems_cn [--max-bytes N] [--no-register]``
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import requests

from ..acquire import register_and_verify
from ..download import USER_AGENT, sha256_file
from ..site_guard import assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-8c0b16140461'
PACKAGE_DIR = Path(r'F:\data\m2610skilldep\设计\UI、UX 设计\国内开源设计系统：Ant Design、TDesign、Arco Design、Semi Design_sd-8c0b16140461')
SOURCE_URL = 'https://github.com/ant-design/ant-design'
REPOS = ('ant-design/ant-design', 'arco-design/arco-design', 'DouyinFE/semi-design', 'Tencent/tdesign')
GAP = 12.0  # 首轮 dl_github.py 的请求间隔
ATTEMPTS = 6
RETRY_WAIT = 30
MAX_TOTAL = 20 * 1024 ** 3


class Throttled(RuntimeError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def _url(repo: str) -> str:
    return f'https://codeload.github.com/{repo}/zip/HEAD'


def _dest(land: Path, repo: str) -> Path:
    return land / 'files' / (repo.replace('/', '__') + '.zip')


def fetch(sess: requests.Session, url: str, dest: Path, max_bytes: int | None) -> dict:
    """Stream to ``dest.part`` (Range-resumed), verify the zip, then rename."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + '.part')
    have = part.stat().st_size if part.exists() else 0
    headers = {'Range': f'bytes={have}-'} if have else {}
    r = sess.get(url, stream=True, timeout=120, headers=headers, allow_redirects=True)
    try:
        if r.status_code == 416:  # .part already complete
            have = -1
        elif reason := throttle_reason(r.status_code, None, expect_body=False):
            raise Throttled(f'{reason} {url}')
        elif r.status_code not in (200, 206):
            r.raise_for_status()
            raise RuntimeError(f'HTTP {r.status_code} {url}')
        if have >= 0:
            if r.status_code == 200:
                have = 0  # 服务端忽略 Range，重来
            n = have
            with open(part, 'ab' if have else 'wb') as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
                    n += len(chunk)
                    if max_bytes is not None and n > max_bytes:
                        raise RuntimeError(f'超出本轮上限 {max_bytes}：{url}')
    finally:
        r.close()
    if not part.exists() or part.stat().st_size == 0:
        raise Throttled(f'空响应 {url}')
    try:
        with zipfile.ZipFile(part) as z:
            if z.testzip() is not None:
                raise zipfile.BadZipFile('crc')
    except zipfile.BadZipFile:
        # 可能是续传拼出的坏文件：丢弃，下一次从头来
        part.unlink(missing_ok=True)
        raise
    os.replace(part, dest)
    return {'url': url, 'final_url': r.url, 'path': 'files/' + dest.name, 'size_bytes': dest.stat().st_size,
            'sha256': sha256_file(dest), 'content_type': r.headers.get('Content-Type', ''), 'fetched_at': _now()}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog='python -m backend.core.skilldep_materials.sites.design_systems_cn',
                                 description=__doc__.splitlines()[0])
    ap.add_argument('--package-dir', type=Path, default=PACKAGE_DIR)
    ap.add_argument('--max-bytes', type=int, help='单个仓库 zip 的下载上限（试跑用，超出即停，.part 保留）')
    ap.add_argument('--no-register', action='store_true', help='不连 CodeHub（不查熔断、不登记）')
    args = ap.parse_args(argv)

    land = args.package_dir / 'originals' / MATERIAL_ID
    mp = land / 'manifest.json'
    manifest = json.loads(mp.read_text(encoding='utf-8'))
    registry = None
    if not args.no_register:
        from ..codehub import CodeHubSkillDep
        registry = CodeHubSkillDep()

    sess = requests.Session()
    sess.headers['User-Agent'] = USER_AGENT
    have = {f['url']: f for f in manifest['files']}
    failed: list[tuple[str, str]] = []
    last = 0.0
    for repo in REPOS:
        url, dest = _url(repo), _dest(land, repo)
        if url in have and dest.exists():
            continue
        total = sum(f['size_bytes'] for f in manifest['files'])
        if total >= MAX_TOTAL:
            failed.append((repo, f'已达单素材 20GB 上限（{total} 字节）'))
            continue
        if registry is not None:
            assert_open(registry, url)
        got = None
        for attempt in range(ATTEMPTS):
            time.sleep(max(0.0, GAP - (time.time() - last)))
            last = time.time()
            try:
                got = fetch(sess, url, dest, args.max_bytes)
                break
            except Throttled as e:
                if registry is not None:
                    print('TRIP', trip(registry, url, str(e)[:200]), flush=True)
                print(f'限流，停：{e}', file=sys.stderr)
                return 3
            except (requests.RequestException, zipfile.BadZipFile) as e:
                print(f'retry {repo} {attempt}: {type(e).__name__} {str(e)[:150]}', flush=True)
                time.sleep(RETRY_WAIT)
            except RuntimeError as e:
                failed.append((repo, str(e)[:150]))
                break
        else:
            failed.append((repo, '重试耗尽'))
        if got:
            manifest['files'].append(got)
            print('got', repo, got['size_bytes'], flush=True)

    files = manifest['files']
    manifest['file_count'] = len(files)
    manifest['payload_bytes'] = sum(f['size_bytes'] for f in files)
    manifest['updated_at'] = _now()
    manifest['failed'] = [list(x) for x in failed]
    mp.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding='utf-8')

    rec = {'device_id': getattr(registry, 'device_id', None), 'device_name': getattr(registry, 'device_name', None),
           'availability': 'windows_local', 'source_url': SOURCE_URL, 'finished_at': _now(),
           'path': land.as_posix(), 'size_bytes': manifest['payload_bytes'], 'manifest_path': mp.as_posix(),
           'manifest_sha256': hashlib.sha256(mp.read_bytes()).hexdigest()}
    if failed:
        rec.update(status='partial', scope={'items': len(files), 'note': '缺：' + '；'.join(f'{a}（{b}）' for a, b in failed)})
    else:
        rec['status'] = 'downloaded'
    print(rec['status'], len(files), manifest['payload_bytes'], flush=True)
    if registry is not None:
        res = register_and_verify(registry, MATERIAL_ID, rec)
        print('REGISTER', res.get('registered'), res.get('register_error'), flush=True)
        if not res.get('registered'):
            return 2
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())

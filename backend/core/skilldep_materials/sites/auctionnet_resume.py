"""Resume the public AuctionNet OSS data ZIPs alongside the first-round repository snapshot.

The first-round acquisition manifest is a legacy ``files`` list.  This thin entry point
validates and converts that one manifest to listing_crawl's URL-keyed format before
delegating crawling, breaker handling, progress and final registration to listing_crawl.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from ..listing_crawl import CONFIG_DIR, load_config, main as listing_main
from ..download import sha256_file

CONFIG_NAME = 'sd-d541bc7b97fe-auctionnet.json'


def _write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(tmp, path)


def _migrate_first_round(cfg: dict) -> None:
    """Preserve and hash-check the legacy repository ZIP while migrating its manifest."""
    root = Path(cfg['out_dir'])
    manifest_path = root / 'manifest.json'
    if not manifest_path.is_file():
        return
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    entries = manifest.get('files')
    if isinstance(entries, dict):  # Already listing_crawl format.
        return
    if not isinstance(entries, list):
        raise ValueError(f'无法识别首轮 manifest 格式：{manifest_path}')

    expected = {entry['source_url']: entry for entry in cfg.get('existing_files') or []}
    files = {}
    for entry in entries:
        url = entry.get('url') or entry.get('source_url')
        baseline = expected.get(url)
        if baseline is None:
            raise ValueError(f'首轮 manifest 含未声明文件，拒绝迁移：{url}')
        rel = Path(baseline['path'])
        target = (root / rel).resolve()
        if not target.is_relative_to(root.resolve()) or not target.is_file():
            raise ValueError(f'首轮文件不存在或路径越界：{target}')
        size = int(baseline['size_bytes'])
        digest = baseline['sha256']
        if target.stat().st_size != size or sha256_file(target) != digest:
            raise ValueError(f'首轮文件校验失败：{target}')
        files[url] = {
            'path': rel.as_posix(), 'source_url': url, 'name': baseline.get('name'),
            'size_bytes': size, 'sha256': digest,
            'fetched_at': entry.get('fetched_at', 'first-round-verified'),
        }
    converted = {
        'material_id': cfg['material_id'], 'name': cfg.get('name'),
        'config': cfg.get('config_name'), 'files': files,
        'file_count': len(files), 'payload_bytes': sum(e['size_bytes'] for e in files.values()),
    }
    _write_json(manifest_path, converted)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    config_arg = next((a for a in args if not a.startswith('-')), CONFIG_NAME)
    cfg_path = Path(config_arg)
    if not cfg_path.is_file():
        cfg_path = CONFIG_DIR / config_arg
    cfg = load_config(cfg_path)

    trial_limit = os.environ.get('SKILLDEP_RESUME_TRIAL')
    trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    if trial_limit is not None and trial_dir:
        # list mode issues one payload request per item; cap item count to the request budget.
        cfg['max_items'] = max(0, min(2, int(trial_limit)))
        cfg['existing_files'] = []
        cfg_path = Path(trial_dir) / 'auctionnet-trial-config.json'
        _write_json(cfg_path, cfg)
        args[args.index(config_arg)] = str(cfg_path)
    else:
        _migrate_first_round(cfg)

    return listing_main(args)


if __name__ == '__main__':
    raise SystemExit(main())

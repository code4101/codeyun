"""Fail closed until PosterLayout's dataset release agreement is authorized.

The public repository ZIP is already acquired. There is no public listing of
the outstanding dataset, so listing_crawl is not applicable. This is a queue
blocker, not a dataset crawler. Normal execution verifies and republishes the
existing partial acquisition with its remaining budget. Trial execution makes
zero requests and writes only an explicitly unsuccessful diagnostic receipt;
it cannot supply an authorized target-data sample or pass a data trial.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from ..acquire import REMOTE_SCOPE_KEYS, register_and_verify
from ..catalog import LOCAL_KEYS, evidence_problem
from ..codehub import CodeHubSkillDep
from ..download import sha256_file


MATERIAL_ID = 'sd-dad8b10d0843'
MAX_BYTES = 20 * 1024 ** 3
MESSAGE = (
    'PosterLayout 数据集下载受 Release Agreement 约束：请先签署协议并发送至 '
    'yinsibo@stu.pku.edu.cn，获得授权后再安排续采。仓库快照已取；'
    '剩余数据集暂无公开机械续采入口，未访问网盘数据。'
)


def register_blocked(registry) -> dict:
    """Verify the first-round payload, then PUT partial and read it back."""
    records = [r for r in registry.acquisitions(MATERIAL_ID)
               if r.get('device_id') == registry.device_id
               and r.get('availability') == 'windows_local']
    if len(records) != 1 or records[0].get('status') != 'partial':
        raise ValueError('需要唯一的本设备 partial 首轮记录，拒绝覆盖其他状态')
    record = {k: v for k, v in records[0].items() if k in LOCAL_KEYS and k != 'recorded_at'}
    if problem := evidence_problem(record, MATERIAL_ID):
        raise ValueError(problem)
    root = Path(record['path']).resolve()
    manifest = json.loads(Path(record['manifest_path']).read_text(encoding='utf-8'))
    total = 0
    for entry in manifest['files']:
        path = (root / entry['path']).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError('首轮 manifest 文件路径无效')
        if path.stat().st_size != entry['size_bytes'] or sha256_file(path) != entry['sha256']:
            raise ValueError(f'首轮文件校验失败：{path}')
        total += entry['size_bytes']
    if total != record['size_bytes']:
        raise ValueError('首轮 payload 总字节与登记不符')
    remaining = max(0, MAX_BYTES - total)
    scope = {k: v for k, v in (record.get('scope') or {}).items() if k in REMOTE_SCOPE_KEYS}
    scope['note'] = (f'{MESSAGE} 已取 {total:,} 字节；20GB 单素材上限 '
                     f'{MAX_BYTES:,} 字节，尚余 {remaining:,} 字节'
                     f'（{remaining / 1024 ** 3:.3f} GiB）；协议获批并提供授权下载入口后再续采。')
    if total > MAX_BYTES:
        scope['note'] += f' 现有文件已超上限 {total - MAX_BYTES:,} 字节，停止新增。'
    record['scope'] = scope
    return register_and_verify(registry, MATERIAL_ID, record)


def main() -> int:
    result = {'material_id': MATERIAL_ID, 'status': 'requires_authorization',
              'reason': MESSAGE, 'source_requests': 0, 'new_payload_bytes': 0,
              'target_data_sample': False, 'registered': False}
    try:
        trial = os.environ.get('SKILLDEP_RESUME_TRIAL')
        trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
        if trial is not None or trial_dir is not None:
            if trial is None or not trial_dir or int(trial) < 0:
                raise ValueError('试跑需同时设置非负请求上限和输出目录')
            out = Path(trial_dir)
            out.mkdir(parents=True, exist_ok=True)
            with (out / 'posterlayout_blocked.json').open('w', encoding='utf-8') as stream:
                json.dump(result, stream, ensure_ascii=False, indent=2)
        else:
            result.update(register_blocked(CodeHubSkillDep(timeout=20, retries=1)))
    except Exception as exc:
        result['error'] = f'{type(exc).__name__}: {exc}'
        code = 1
    else:
        code = 3 if trial is not None or result['registered'] else 1
    # pythonw.exe (the queue's interpreter) has no standard streams.
    if sys.stderr is not None:
        print(json.dumps(result, ensure_ascii=False, indent=2), file=sys.stderr)
    return code


if __name__ == '__main__':
    raise SystemExit(main())

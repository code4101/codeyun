"""JEC-QA continuation boundary: refuse automated retrieval behind its identity gate.

The first acquisition contains only the GitHub repository entry-page sample (0 local
bytes). The question corpus is distributed only after a person supplies identity,
school email, purpose, and accepts the dataset terms. This module deliberately makes
no HTTP requests and does not automate that access gate.

Production invocation registers a partial acquisition and verifies it by read-back.
Resume-trial invocation writes a JSON gate report only to the supplied trial directory,
does not contact CodeHub, and exits nonzero as required for a gated source.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from ..acquire import register_and_verify

MATERIAL_ID = 'sd-98f0ea2f846a'
SOURCE_URL = 'https://github.com/thunlp/jec-qa'
# The first-round raw directory; intentionally never created or modified by this module.
ROOT = Path('F:/CodeYun/materials/m2610skilldependency/sd-98f0ea2f846a')
MAX_BYTES = 20 * 1024 ** 3
NOTE = (
    '首轮仅取 GitHub 仓库入口页样本，本地已取 0 字节；题库全量数据需先由申请人填写姓名、学校邮箱、'
    '用途并接受数据集许可条件后获取，属于实名申请门槛。本工具不自动申请、不绕过门槛，故全量题目未取。'
    f'单素材上限 {MAX_BYTES} 字节；当前已取 0 字节，余量 {MAX_BYTES} 字节。'
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def _report() -> dict:
    return {
        'material_id': MATERIAL_ID,
        'source_url': SOURCE_URL,
        'status': 'partial',
        'downloaded_bytes': 0,
        'scope': {'items': 0, 'note': NOTE},
        'stopped': '题库数据需要实名申请；未发起请求、未自动申请或绕过。',
    }


def main() -> int:
    trial_n = os.environ.get('SKILLDEP_RESUME_TRIAL')
    trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    if trial_n is not None or trial_dir is not None:
        if not trial_n or not trial_dir:
            print('SKILLDEP_RESUME_TRIAL 与 SKILLDEP_RESUME_TRIAL_DIR 必须同时设置', file=sys.stderr)
            return 3
        try:
            limit = int(trial_n)
        except ValueError:
            print('SKILLDEP_RESUME_TRIAL 必须是非负整数', file=sys.stderr)
            return 3
        if limit < 0:
            print('SKILLDEP_RESUME_TRIAL 必须是非负整数', file=sys.stderr)
            return 3
        report = _report()
        report.update(request_limit=limit, requests_sent=0, trial=True)
        out = Path(trial_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / 'access-gate.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 3

    from ..codehub import CodeHubSkillDep

    hub = CodeHubSkillDep()
    record = {
        'device_id': hub.device_id,
        'device_name': hub.device_name,
        'availability': 'windows_local',
        'status': 'partial',
        'path': ROOT.as_posix(),
        'size_bytes': 0,
        'source_url': SOURCE_URL,
        'finished_at': _now(),
        'scope': {'items': 0, 'note': NOTE},
    }
    result = register_and_verify(hub, MATERIAL_ID, record)
    print(json.dumps({'acquisition': record, 'register_readback': result}, ensure_ascii=False, indent=2))
    if not result.get('registered'):
        return 1
    return 3


if __name__ == '__main__':
    raise SystemExit(main())

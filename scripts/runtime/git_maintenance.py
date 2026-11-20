"""Git maintenance CLI. Exit 0: normal/skip; exit 1: AI attention required."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT.parent / 'xlproject' / 'src'))
sys.path.insert(0, str(ROOT))
import xlproject.loadenv  # noqa: E402,F401 - load the active instance before settings

from backend.core.maintenance.git_maintenance import (  # noqa: E402
    get_git_maintenance_status, run_git_maintenance, summarize_git_maintenance_report,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--status', action='store_true', help='只读取上轮报告')
    parser.add_argument('--push-only', action='store_true', help='仅核验和处理已有推送积压')
    args = parser.parse_args()
    result = get_git_maintenance_status() if args.status else run_git_maintenance(
        push_only=args.push_only, progress=lambda message: print(message, file=sys.stderr, flush=True))
    print(json.dumps(summarize_git_maintenance_report(result), ensure_ascii=False, indent=2))
    return int(bool(result.get('needs_attention')))


if __name__ == '__main__':
    raise SystemExit(main())

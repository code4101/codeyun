"""Deterministic WeChat official-account GUI: inspect identity, follow, read latest bodies.

Examples: uv run python scripts/messaging/wechat_official.py inspect 新智元 --account wxid_...
Follow/latest require --username gh_... obtained by inspect; no name-only subscription.
The provider owns the desktop lease, account verification, window cleanup and article cache.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['inspect', 'follow', 'latest'])
    parser.add_argument('name')
    parser.add_argument('--account', required=True, help='操作微信账号 wxid')
    parser.add_argument('--username', help='已核验的公众号 gh_ ID；follow/latest 必填')
    parser.add_argument('--count', type=int, default=3)
    parser.add_argument('--include-text', action='store_true', help='输出文章全文；默认只输出标题、来源和正文缓存路径')
    args = parser.parse_args()
    if args.action != 'inspect' and not args.username:
        parser.error('follow/latest 必须指定 --username')
    from backend.core.attendance.independent_engine_adapter import ensure_attendance_engine_importable
    ensure_attendance_engine_importable()
    import xlproject.loadenv  # live environment before account/archive provider imports
    from backend.core.messaging.wechat_social import inspect_official_account, read_latest_official_articles
    if args.action == 'latest':
        result = read_latest_official_articles(args.name, sender_account_id=args.account,
                                              expected_username=args.username, max_items=args.count)
        if not args.include_text:
            result = {**result, 'articles': [{**{k: v for k, v in item.items() if k != 'text'},
                'text_chars': len(item.get('text') or '')} for item in result['articles']]}
    else:
        result = inspect_official_account(args.name, sender_account_id=args.account, max_items=args.count,
                                          follow_username=args.username if args.action == 'follow' else None)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()

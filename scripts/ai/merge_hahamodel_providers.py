"""把 hahamodel 拆分的 4 张自定义来源卡片合并成一张 custom-hahamodel（每个 Key 带模型清单）。

一次性、幂等：已合并的用户直接跳过。只输出打码 Key。

用法：uv run python scripts/ai/merge_hahamodel_providers.py
"""
from __future__ import annotations

import sys as _sys
from pathlib import Path as _Path
_repo_root = str(_Path(__file__).resolve().parents[2])
if _repo_root not in _sys.path:
    _sys.path.insert(0, _repo_root)


import json

from sqlmodel import Session

from backend.core.ai.provider_key_merge import migrate_hahamodel_split_providers
from backend.db import engine


def main() -> None:
    with Session(engine) as session:
        results = migrate_hahamodel_split_providers(session)
    print(json.dumps({"migrated_users": len(results), "results": results}, ensure_ascii=False))


if __name__ == "__main__":
    main()

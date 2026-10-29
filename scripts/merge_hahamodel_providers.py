"""把 hahamodel 拆分的 4 张自定义来源卡片合并成一张 custom-hahamodel（每个 Key 带模型清单）。

一次性、幂等：已合并的用户直接跳过。只输出打码 Key。

用法：uv run python scripts/merge_hahamodel_providers.py
"""
from __future__ import annotations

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

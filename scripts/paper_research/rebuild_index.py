"""显式更新论文首页目录缓存：uv run python scripts/paper_research/rebuild_index.py。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import xlproject.loadenv
from backend.core.paper_research.discovery import rebuild_discovery_cache

if __name__ == '__main__':
    result = rebuild_discovery_cache()
    print('目录缓存已更新：', len(result['items']), '篇')

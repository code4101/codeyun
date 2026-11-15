"""模型接口不可读时的官方目录后备源；只解析有明确型号字段的公开数据，不猜型号。"""
from __future__ import annotations

from functools import lru_cache
from html.parser import HTMLParser
import json
import time
from urllib.parse import urlparse
from urllib.request import urlopen

PUBLIC_302_CATALOG = 'https://price.302.ai/pricing/'


def parse_302_public_catalog(html: str) -> list[str]:
    """官网 astro-input 的 data-message 是聊天模型报价目录，model 字段即 API 型号。"""
    models: set[str] = set()
    class Parser(HTMLParser):
        def handle_starttag(self, tag, attrs):
            raw = dict(attrs).get('data-message') if tag == 'astro-input' else None
            if not raw:
                return
            data = json.loads(raw)
            if not isinstance(data, list):
                return
            for group in data:
                for item in group.get('list', []):
                    model = item.get('model')
                    if isinstance(model, str) and model.strip():
                        models.add(model.strip())
    Parser().feed(html)
    if not models:
        raise ValueError('官方目录结构已变化，未取得可核实的型号')
    return sorted(models)


@lru_cache(maxsize=8)
def _public_302_models(day: int) -> tuple[str, ...]:
    # 缓存最多八个日切片；公开目录不因每把 Key 重复下载。
    with urlopen(PUBLIC_302_CATALOG, timeout=20) as response:
        html = response.read(16 * 1024 * 1024).decode('utf-8')
    return tuple(parse_302_public_catalog(html))


def discover_public_model_catalog(resource: dict) -> dict | None:
    """公开目录只能证明供应平台提供型号，不能冒充当前 Key 的鉴权成功。"""
    if urlparse(resource.get('base_url', '')).hostname != 'api.302.ai':
        return None
    return {'models': list(_public_302_models(int(time.time() // 86400))), 'source_url': PUBLIC_302_CATALOG}

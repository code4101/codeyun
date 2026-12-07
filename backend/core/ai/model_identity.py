"""逻辑模型身份与供应原始调用 ID 分离；规则与前端共享，未知命名保持原样。"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

_HERE = Path(__file__).parent
ALIASES = json.loads((_HERE / 'modelAliases.json').read_text(encoding='utf-8'))
RULES = json.loads((_HERE / 'modelIdentityRules.json').read_text(encoding='utf-8'))
VERSION = RULES['version']
_PREFIX = re.compile(RULES['prefix'], re.I)


@lru_cache(maxsize=16384)
def canonical_model(model: str) -> str:
    """已知型号去除供应命名空间并合并已核实模式；不同版本与自定义型号仍保留。"""
    name = model.strip()
    if name.startswith('@'):
        return name
    parts = name.split('/')
    if len(parts) >= 2 and _PREFIX.match(parts[-1]):
        name = parts[-1]
        if parts[-2].lower() == RULES['native_free_namespace'] and name.lower().endswith('-free'):
            name = name[:-5]
    if '/' in name or not _PREFIX.match(name):
        return ALIASES.get(name, name)
    name = name.lower()
    for suffix in RULES['routing_suffixes']:
        if name.endswith(suffix):
            name = name[:-len(suffix)]
            break
    name = re.sub(r'^(claude-(?:opus|sonnet|haiku|fable)-\d+)\.(\d+)', r'\1-\2', name)
    return ALIASES.get(name, name)

"""供应模型目录的名称归一、家族归类和只读型号发现。

家族与代际只影响页面分组和默认排序，不承诺调用能力；实际可用性以供应 API 为准。
本模块只查询型号列表，不发推理请求。
"""
from __future__ import annotations

import json
import re
import urllib.request
from functools import lru_cache
from typing import Any
from urllib.parse import urlparse

from backend.core.ai.model_identity import canonical_model
from backend.core.devices.lingnet_directory import LingnetError

#: 已核实的网关：OpenAI 兼容地址，以及同一供应的其他协议地址。
GATEWAYS: list[tuple[str, str, str, dict[str, str]]] = [
    ('https://origincoder.com/v1', 'origincoder', 'OriginCoder', {'anthropic': 'https://origincoder.com'}),
    ('https://hahamodel.com/v1', 'hahamodel', 'hahamodel',
     {'anthropic': 'https://hahamodel.com', 'gemini': 'https://hahamodel.com'}),
    ('https://opencode.ai/inference/go/openai/v1', 'opencode-go', 'OpenCode Go',
     {'anthropic': 'https://opencode.ai/inference/go/anthropic', 'gemini': 'https://opencode.ai/inference/go/google'}),
    ('https://api.deepseek.com/v1', 'deepseek', 'DeepSeek', {'anthropic': 'https://api.deepseek.com/anthropic'}),
    ('https://openrouter.ai/api/v1', 'openrouter', 'OpenRouter', {'anthropic': 'https://openrouter.ai/api'}),
    # 智谱 GLM Coding Plan：OpenAI 兼容与 Anthropic Messages 两个入口均已实测。
    ('https://open.bigmodel.cn/api/coding/paas/v4', 'zhipu', '智谱',
     {'anthropic': 'https://open.bigmodel.cn/api/anthropic'}),
]

#: 模型家族：按名字前缀归（去掉 vendor/ 前缀），认不出的取第一段。
FAMILIES: list[tuple[str, str]] = [
    (r'claude', 'Claude'), (r'(gpt|o\d|codex|chatgpt|chat-latest)', 'GPT'), (r'(qwen|qwq)', 'Qwen'),
    (r'(gemini|gemma)', 'Gemini'), (r'deepseek', 'DeepSeek'), (r'(glm|chatglm)', 'GLM'),
    (r'(kimi|moonshot)', 'Kimi'), (r'(minimax|abab)', 'MiniMax'), (r'grok', 'Grok'), (r'doubao', '豆包'),
    (r'llama', 'Llama'), (r'mistral', 'Mistral'), (r'big-pickle', 'Big Pickle'), (r'mimo', 'MiMo'),
    (r'nemotron', 'Nemotron'), (r'longcat', 'LongCat'), (r'beam', 'Beam'), (r'flint', 'Flint'),
    (r'iceman', 'Iceman'), (r'inkling', 'Inkling'),
]

_FAMILY_LABELS = {label for _, label in FAMILIES}


@lru_cache(maxsize=8192)
def family_of(model: str) -> str:
    name = canonical_model(model).lower().rsplit('/', 1)[-1]
    for pattern, label in FAMILIES:
        if re.match(pattern, name):
            return label
    head = re.split(r'[-_:.\d]', name)[0] or name
    return head[:1].upper() + head[1:]


def normalize_catalog_family(family: str) -> str:
    """未知前缀归其他，不凭型号前缀新建未经核实的品牌家族。"""
    return family if family in _FAMILY_LABELS else '其他'


def catalog_family_of(model: str) -> str:
    return normalize_catalog_family(family_of(model))


def model_generation_key(model: str) -> tuple:
    """家族内默认按代际降序（6.10 > 6.2 > 6）；同代按名称。

    兼容 Claude 的 4-6 写法与 vendor/ 前缀；日期、参数量不作为小版本。
    无数字代际的别名排在有代际的模型后，人工清单顺序由 family_catalog 优先保留。
    """
    name = canonical_model(model).lower().rsplit('/', 1)[-1]
    match = re.search(r'\d+(?:[.-]\d+)*', name)
    version = []
    if match:
        parts = re.split(r'[.-]', match.group())
        if re.match(r'[bm](?:\b|[-_])', name[match.end():]):
            parts = parts[:-1]  # Qwen 的 32b / 235b 是参数量，不是代际。
        for part in parts:
            if int(part) >= 100:
                break
            version.append(int(part))
    return (tuple(-n for n in (version + [0] * 4)[:4]), name, model)


def _provider_of(item: dict[str, Any]) -> tuple[str, str, dict[str, str]]:
    """资源属于哪个供应商、各协议的地址。"""
    base = str(item.get('base_url') or '').rstrip('/')
    for openai, pid, label, others in GATEWAYS:
        if base == openai:
            return pid, label, {'openai': openai, **others}
    host = urlparse(base).hostname or 'unknown'
    pid = re.sub(r'^(api|www)\.', '', host).split('.')[0] if not host.startswith(('127.', 'localhost')) else 'local'
    if item.get('kind') == 'ollama':
        return pid, 'Ollama', {'openai': base + '/v1'}
    label = str(item.get('label') or pid)
    if item.get('kind', 'openai_compatible') == 'openai_compatible':
        return pid, label, {'openai': base}
    kind = item.get('kind')
    return pid, label, {kind: base} if kind in ('anthropic', 'gemini') else {}


def list_models(endpoints: dict[str, str], key: str, timeout: int = 30) -> list[str]:
    """按供应支持的协议取模型列表（优先 OpenAI 兼容的 /models）。"""

    def get(url: str, headers: dict[str, str]) -> dict[str, Any]:
        request = urllib.request.Request(url, headers={'user-agent': 'codeyun/0.1', 'accept': 'application/json', **headers})
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read())

    if 'openai' in endpoints:
        data = get(f"{endpoints['openai']}/models", {'authorization': f'Bearer {key}'} if key else {})
        items = data.get('data') if isinstance(data, dict) else data
        names = [str(m.get('id') or m.get('name') or '') for m in items or [] if isinstance(m, dict)]
        if not names and isinstance(data, dict) and data.get('models'):  # Ollama 原生格式
            names = [str(m.get('name') or '') for m in data['models']]
    elif 'anthropic' in endpoints:
        data = get(f"{endpoints['anthropic']}/v1/models?limit=1000",
                   {'x-api-key': key, 'anthropic-version': '2023-06-01'})
        names = [str(m.get('id') or '') for m in data.get('data') or []]
    elif 'gemini' in endpoints:
        data = get(f"{endpoints['gemini']}/v1beta/models?pageSize=1000", {'x-goog-api-key': key})
        names = [str(m.get('name') or '').removeprefix('models/') for m in data.get('models') or []]
    else:
        raise LingnetError('不知道这个供应怎么取模型列表')
    return sorted({n for n in names if n})


def discover_resource_models(resource: dict[str, Any], key: str, timeout: int = 25) -> list[str]:
    """按登记的供应地址和协议发现型号；协议回退由这里处理。只读，不调用推理。"""
    endpoints = _provider_of(resource)[2]
    failures = []
    for protocol, base in endpoints.items():
        try:
            return list_models({protocol: base}, key, timeout)
        except Exception as exc:
            failures.append(exc)
    if failures:
        raise failures[0]
    raise LingnetError('该供应没有可读取的模型目录接口')

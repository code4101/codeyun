"""PDF 解析块的忠实中文翻译与内容寻址缓存。

翻译只补充 doc.json 中每个块的 zh 字段，不复制底层请求或凭据。缓存键由
翻译规范版本和规范化原文共同计算，因此重复构建完全相同的 PDF 时不调用模型。
"""

from __future__ import annotations

import hashlib
import html
import json
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from backend.core.ai.chat import OllamaClientError, chat_with_provider
from backend.core.ai.system_resources import resolve_system_ai_resource
from backend.db import engine
from sqlmodel import Session

from .settings import get_settings


TRANSLATION_VERSION = "paper-zh-v1"
TRANSLATION_MODEL = "gpt-6-luna"
CACHE_SCHEMA_VERSION = 1
CACHE_MAX_ITEMS = 20_000
BATCH_MAX_CHARS = 14_000
BATCH_MAX_ITEMS = 24
TRANSLATABLE_TYPES = frozenset({"title", "h", "p", "fig", "table"})
CITE_RE = re.compile(r"\[(\d+(?:\s*[,–-]\s*\d+)*)\]")
_LOCK = threading.RLock()

SYSTEM_PROMPT = """你是严谨的计算机论文译者。把输入中的每一块英文忠实翻译为简体中文。

规则：
1. 逐块完整翻译，不概述、不删节、不合并，也不补充原文没有的信息。
2. 保留数学公式、代码、变量名、URL、引用编号和 Markdown 标记；不要翻译代码或标识符。
3. 论文术语使用计算机领域自然、准确的中文表达，并在必要处保留英文术语。
4. 人名、学校、实验室只在原文或公开可靠对应关系明确时写中文；不确定时保留原文，禁止猜测。
5. 输出必须是 JSON 对象：{"translations":[{"id":"...","zh":"..."}]}；每项只包含 id 和 zh，id 必须与输入完全一致，不得遗漏或增加。
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _plain(value: str) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", "", value or ""))
    return re.sub(r"\s+", " ", text).strip()


def _digest(text: str) -> str:
    return hashlib.sha256(f"{TRANSLATION_VERSION}\0{text}".encode("utf-8")).hexdigest()


def _cache_path() -> Path:
    return get_settings().data_dir / "cache" / "paper-translation-v1.json"


def _is_chinese(text: str) -> bool:
    han = len(re.findall(r"[\u3400-\u9fff]", text))
    latin = len(re.findall(r"[A-Za-z]", text))
    return han >= 4 and han >= latin * 0.18


def _load_cache() -> dict[str, Any]:
    path = _cache_path()
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        value = {}
    if not isinstance(value, dict) or value.get("schema_version") != CACHE_SCHEMA_VERSION:
        value = {}
    items = value.get("items")
    if not isinstance(items, dict):
        items = {}
    return {
        "schema_version": CACHE_SCHEMA_VERSION,
        "translation_version": TRANSLATION_VERSION,
        "items": items,
    }


def _atomic_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def _save_cache(cache: dict[str, Any]) -> None:
    items = cache.setdefault("items", {})
    if len(items) > CACHE_MAX_ITEMS:
        ordered = sorted(
            items.items(),
            key=lambda item: str(item[1].get("updated_at") or "") if isinstance(item[1], dict) else "",
        )
        for key, _value in ordered[: len(items) - CACHE_MAX_ITEMS]:
            items.pop(key, None)
    _atomic_json(_cache_path(), cache)


def _batches(items: list[tuple[str, str]]) -> Iterable[list[tuple[str, str]]]:
    batch: list[tuple[str, str]] = []
    size = 0
    for item in items:
        item_size = len(item[1])
        if batch and (len(batch) >= BATCH_MAX_ITEMS or size + item_size > BATCH_MAX_CHARS):
            yield batch
            batch = []
            size = 0
        batch.append(item)
        size += item_size
    if batch:
        yield batch


def _resource_arguments() -> dict[str, Any]:
    with Session(engine) as session:
        config = resolve_system_ai_resource(session=session, provider_id="custom-openai")
    base_url = str(config.get("base_url") or "").strip()
    api_key = str(config.get("api_key") or "").strip()
    if not base_url or not api_key:
        raise RuntimeError("系统 AI 翻译资源未配置")
    extra_providers = tuple(config.get("extra_providers") or ())
    return {
        "provider_id": "custom-openai",
        "base_url": base_url,
        "api_key": api_key,
        "extra_providers": extra_providers,
        "model": TRANSLATION_MODEL,
    }


def _extract_json(content: str) -> list[dict[str, Any]]:
    text = content.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.I)
    text = re.sub(r"\s*```$", "", text)
    value = json.loads(text)
    if isinstance(value, dict):
        value = value.get("translations") or value.get("items")
    if not isinstance(value, list):
        raise ValueError("翻译结果不是 JSON 数组")
    return [item for item in value if isinstance(item, dict)]


def _translate_batch(batch: list[dict[str, str]], resource: dict[str, Any]) -> dict[str, str]:
    response = chat_with_provider(
        provider_id=resource["provider_id"],
        base_url=resource["base_url"],
        api_key=resource["api_key"],
        extra_providers=resource["extra_providers"],
        model=resource["model"],
        system_prompt=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": json.dumps(batch, ensure_ascii=False)}],
        response_format="json",
        timeout_seconds=240,
    )
    content = str(response.get("content") or "")
    items = _extract_json(content)
    expected = {item["id"] for item in batch}
    result: dict[str, str] = {}
    for item in items:
        item_id = str(item.get("id") or "")
        zh = str(item.get("zh") or "").strip()
        if item_id in expected and zh:
            result[item_id] = zh
    if set(result) != expected:
        raise ValueError("翻译结果缺少部分块或标识不一致")
    return result


def _render_inline(text: str, refs: set[int]) -> str:
    raw = html.escape(text, quote=False)

    def citation(match: re.Match[str]) -> str:
        numbers = [int(part) for part in re.findall(r"\d+", match.group(1))]
        if not numbers or any(number not in refs for number in numbers):
            return match.group(0)
        inner = ", ".join(f'<a class="ltx_ref" href="#bib.bib{number}">{number}</a>' for number in numbers)
        return f'<cite class="ltx_cite">[{inner}]</cite>'

    return CITE_RE.sub(citation, raw)


def translate_document(doc: dict[str, Any]) -> dict[str, Any]:
    """补齐 doc 中标题、章节、正文、图和表题的中文；返回本次翻译统计。"""
    blocks = [block for block in doc.get("blocks", []) if isinstance(block, dict)]
    refs = {
        int(block["id"].removeprefix("bib.bib"))
        for block in blocks
        if str(block.get("id") or "").startswith("bib.bib") and str(block.get("id") or "").removeprefix("bib.bib").isdigit()
    }
    targets: list[tuple[dict[str, Any], str]] = []
    for block in blocks:
        if block.get("t") not in TRANSLATABLE_TYPES or block.get("zh"):
            continue
        source = _plain(str(block.get("en") or ""))
        if source:
            targets.append((block, source))
    if not targets:
        return {"total": 0, "translated": 0, "cache_hits": 0, "ai_items": 0, "batches": 0}

    with _LOCK:
        cache = _load_cache()
        cache_items = cache["items"]
        translations: dict[str, str] = {}
        pending_by_key: dict[str, str] = {}
        cache_hits = 0
        for _block, source in targets:
            key = _digest(source)
            entry = cache_items.get(key)
            zh = entry.get("zh") if isinstance(entry, dict) else None
            if isinstance(zh, str) and zh.strip():
                translations[key] = zh.strip()
                cache_hits += 1
            elif _is_chinese(source):
                translations[key] = source
            else:
                pending_by_key.setdefault(key, source)

        pending = list(pending_by_key.items())
        resource = _resource_arguments() if pending else None
        ai_items = 0
        sent_batches = 0
        for chunk in _batches(pending):
            payload = [{"id": key, "source": source} for key, source in chunk]
            result = _translate_batch(payload, resource or {})
            sent_batches += 1
            ai_items += len(result)
            updated_at = _now()
            for key, zh in result.items():
                translations[key] = zh
                cache_items[key] = {"zh": zh, "updated_at": updated_at}
            _save_cache(cache)

        for block, source in targets:
            block["zh"] = _render_inline(translations[_digest(source)], refs)
        return {
            "total": len(targets),
            "translated": len(targets),
            "cache_hits": cache_hits,
            "ai_items": ai_items,
            "batches": sent_batches,
        }


def translation_complete(doc: dict[str, Any]) -> bool:
    for block in doc.get("blocks", []):
        if not isinstance(block, dict) or block.get("t") not in TRANSLATABLE_TYPES:
            continue
        if _plain(str(block.get("en") or "")) and not str(block.get("zh") or "").strip():
            return False
    return True


__all__ = [
    "TRANSLATION_VERSION",
    "OllamaClientError",
    "translate_document",
    "translation_complete",
]

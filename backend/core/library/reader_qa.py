"""阅读问答的稳定入口与执行器。

阅读策略由 reading_policy 按代更新；Passage、预算上限、模型/联网执行和错误
语义由此处持有。一轮回答先捕获提示词与历史，再运行原有工具循环，更新不重放请求。
来源授权及对话持久化仍由调用方负责。
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from backend.core.ai.app_config import AI_APP_OPENAI_MODEL

CONTEXT_LIMIT = 16_000
HISTORY_LIMIT = 6_000
MODEL = AI_APP_OPENAI_MODEL


@dataclass
class Passage:
    title: str
    text: str
    chapter_id: str = ""
    page: int | None = None


def question_terms(question: str) -> list[str]:
    """英文词与中文二元词；过滤提问套话，避免整句精确搜索。"""
    return _policy.call("question_terms", question=question)


def relevance(passage: Passage, terms: list[str]) -> int:
    return _policy.call("relevance", passage=passage, terms=terms)


def excerpt(text: str, terms: list[str], limit: int) -> str:
    """保留开头及命中窗口，长章节尾部的证据仍能进入上下文。"""
    return _policy.call("excerpt", text=text, terms=terms, limit=limit)


def html_passages(html: str, toc: list[dict]) -> list[Passage]:
    """按目录锚点切一次文本流，嵌套 article/heading 不重复计入正文。"""
    return _policy.call("html_passages", html=html, toc=toc)


def select_context(title: str, location: str, passages: list[Passage], current_ids: set[str],
                   question: str, *, toc: str = "", warnings: list[str] | None = None) -> dict:
    return _policy.call("select_context", title=title, location=location, passages=passages, current_ids=current_ids, question=question, toc=toc, warnings=warnings)


def bounded_history(history: list[dict]) -> list[dict]:
    return _policy.call("bounded_history", history=history)


def answer_question(context: dict, question: str, history: list[dict], runtime: dict) -> dict:
    """先提供书籍证据，由模型按需调用只读联网工具；最多两轮、四次工具调用。"""
    from backend.core.ai.chat import chat_with_provider, get_ai_provider
    from backend.core.web_content.reading import TOOLS, ReadingWebError, search_web, read_webpage
    if not context["sources"]:
        return {"answer": "请先完成本页 OCR，再提问书中内容。" if any("OCR" in warning for warning in context.get("warnings", [])) else "请先加载书籍正文。",
                "model": runtime.get('model') or MODEL, "sources": [], "context": context}
    system, messages = prepare_messages(context, question, history, str(datetime.now(ZoneInfo("Asia/Shanghai")).date()))
    provider = get_ai_provider(runtime["provider"], base_url=runtime["base_url"], api_key=runtime["api_key"], extra_providers=runtime["extra_providers"])
    deadline, used, web_sources = time.monotonic() + 90, 0, {}
    for turn in range(3):
        tool_options = {"tools": TOOLS, "tool_choice": "none" if turn == 2 or used >= 4 else "auto"} if provider.kind == "openai_compatible" else {}
        result = chat_with_provider(
            provider_id=runtime["provider"], base_url=runtime["base_url"], api_key=runtime["api_key"],
            extra_providers=runtime["extra_providers"], model=runtime["model"], system_prompt=system,
            messages=messages, temperature=0.3, timeout_seconds=max(1, deadline - time.monotonic()), **tool_options,
        )
        calls = result.get("tool_calls") or []
        if not calls:
            break
        if turn == 2:
            raise ValueError("模型没有结束工具调用")
        messages.append(result["message"])
        for call in calls:
            try:
                if used >= 4 or time.monotonic() >= deadline - 10:
                    raise ValueError("本轮联网预算已用完，请用已有资料回答")
                used += 1
                function = call.get("function") or {}
                args = json.loads(function.get("arguments", "{}"))
                if not isinstance(args, dict):
                    raise ValueError("工具参数需为对象")
                if function.get("name") == "web_search":
                    rows = search_web(args.get("query"))
                elif function.get("name") == "read_webpage":
                    rows = [read_webpage(args.get("url"))]
                else:
                    raise ValueError("未知工具")
                for row in rows:
                    web_sources[row["url"]] = {"title": row["title"], "url": row["url"]}
                output = {"sources": rows}
            except (ValueError, ReadingWebError) as exc:
                output = {"error": str(exc)}
            messages.append({"role": "tool", "tool_call_id": call["id"], "content": json.dumps(output, ensure_ascii=False)})
    if not result.get("content", "").strip():
        raise ValueError("模型没有返回正文")
    return {"answer": result["content"], "model": result.get("model") or runtime["model"],
            "sources": context["sources"], "context": context, "web_sources": list(web_sources.values())}


def prepare_messages(context: dict, question: str, history: list[dict], today: str) -> tuple[str, list[dict]]:
    """Capture one prompt/history plan before any model or web request."""
    return _policy.call("prepare_messages", context, question, history, today)

from backend.core.services.local_functions import LocalFunctions
_policy = LocalFunctions("backend/core/library/reading_policy.py",
    {"question_terms": question_terms, "relevance": relevance, "excerpt": excerpt, "html_passages": html_passages, "select_context": select_context, "bounded_history": bounded_history, "prepare_messages": prepare_messages})
_policy.snapshot()

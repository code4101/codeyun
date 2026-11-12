"""论文十问：固定模板与每篇论文的人工／AI 分析文件分离。"""

from __future__ import annotations

import json
from typing import Any, Optional

from fastapi import APIRouter, Depends

from backend.core.access.feature_access_guard import require_feature_access_dependency
from backend.models import User

from .papers import sources


FEATURE_KEY = "paper-research.papers"
guard = Depends(require_feature_access_dependency(FEATURE_KEY))
router = APIRouter(prefix="/papers", tags=["paper-analysis"])

TEMPLATE_ID = "paper-ten-questions"
TEMPLATE_VERSION = 1
ANALYSIS_FILE = "paper_analysis.json"

QUESTIONS = (
    {"id": "q1", "question": "论文试图解决什么问题？"},
    {"id": "q2", "question": "这是否是一个新的问题？"},
    {"id": "q3", "question": "这篇文章要验证什么科学假设？"},
    {"id": "q4", "question": "有哪些相关研究？如何归类？谁是领域内值得关注的研究者？"},
    {"id": "q5", "question": "论文解决方案的关键是什么？"},
    {"id": "q6", "question": "实验是如何设计的？"},
    {"id": "q7", "question": "用于定量评估的数据集是什么？代码是否开源？"},
    {"id": "q8", "question": "实验结果有没有很好地支持需要验证的科学假设？"},
    {"id": "q9", "question": "这篇论文到底有什么贡献？"},
    {"id": "q10", "question": "下一步有什么工作可以继续深入？"},
)

GROUPS = (
    {"id": "position", "title": "研究定位", "questions": ["q1", "q2", "q3", "q4"]},
    {"id": "evidence", "title": "方法与证据", "questions": ["q5", "q6", "q7", "q8"]},
    {"id": "contribution", "title": "贡献与延伸", "questions": ["q9", "q10"]},
)


def template() -> dict[str, Any]:
    return {
        "id": TEMPLATE_ID,
        "version": TEMPLATE_VERSION,
        "title": "论文十问",
        "description": "用十个固定问题定位问题、检查证据并提炼贡献。",
        "groups": [dict(group) for group in GROUPS],
    }


def _read_answers(path) -> tuple[dict[str, Any], str, list[str]]:
    if not path.is_file():
        return {}, "", []
    raw = json.loads(path.read_text(encoding="utf-8"))
    if raw.get("template") not in (None, TEMPLATE_ID):
        return {}, "", []
    answers = raw.get("answers") or raw.get("questions") or {}
    return answers if isinstance(answers, dict) else {}, str(raw.get("analyzed_at") or ""), list(raw.get("basis") or [])


def get_analysis(key: str, user: Optional[User] = guard) -> dict[str, Any]:
    """返回固定十问；没有分析文件时仍返回模板，页面可提示尚未分析。"""
    answers, analyzed_at, basis = _read_answers(sources(key) / ANALYSIS_FILE)
    items = []
    for number, question in enumerate(QUESTIONS, 1):
        value = answers.get(question["id"])
        if isinstance(value, str):
            value = {"answer": value}
        value = value if isinstance(value, dict) else {}
        items.append({
            **question,
            "number": number,
            "answer": str(value.get("answer") or "").strip(),
            "evidence": [str(item) for item in value.get("evidence") or []],
        })
    return {
        "template": template(),
        "available": bool(analyzed_at and all(item["answer"] for item in items)),
        "analyzed_at": analyzed_at,
        "basis": basis,
        "questions": items,
    }


@router.get("/{key}/analysis")
def paper_analysis(key: str, user: Optional[User] = guard) -> dict[str, Any]:
    return get_analysis(key, user)

"""读论文时右侧的会话：直接用灵网的会话（Claude Code / Codex，可选模型、资源），工作目录是这篇论文的目录。

接口只负责准备工作目录 <论文目录>/sources/paper_chat/（目录见 paper_library.py）：paper.md（论文全文，英文原文）+ CLAUDE.md / AGENTS.md（交代背景），
两种 AI 进目录就自动读到背景；会话本身、模型选择、历史都走灵网。灵网会话只有超管能用，接口同样只给超管。
论文全文优先取 arXiv HTML 版拆出的块（sources/paper_html/doc.json），没有就用 PDF 对照译文里的英文段落（sources/paper.zh.json）。
"""

from __future__ import annotations

import html
import json
import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from backend.core.access.auth import get_current_active_superuser
from backend.models import User

from .papers import sources
from .paper_metadata import enrich_document

MAX_PAPER_CHARS = 400_000

router = APIRouter(prefix="/papers", tags=["papers"])


def _plain(h: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", h or ""))).strip()


def paper_text(key: str) -> str:
    """论文全文（英文原文），标题、章节用 Markdown 标记，参考文献按原位置保留（回答引用编号时能对上）。"""
    src = sources(key)
    doc = src / "paper_html" / "doc.json"
    lines: list[str] = []
    if doc.exists():
        document = enrich_document(json.loads(doc.read_text(encoding="utf-8")), doc.with_name("arxiv.html"))
        for b in document["blocks"]:
            text = _plain(b.get("en") or "")
            if b["t"] == "title":
                lines.append(f"# {text}")
                if document.get("author_groups"):
                    lines.append("署名：" + "；".join(document["author_groups"]))
                if document.get("affiliations"):
                    lines.append("作者单位：" + "；".join(document["affiliations"]))
            elif b["t"] == "h":
                lines.append(f"{'#' * min((b.get('level') or 1) + 1, 5)} {text}")
            elif b["t"] in ("fig", "table"):
                body = _plain(b.get("text") or b.get("html") or "") if b["t"] == "table" else ""
                lines.append(f"[{b.get('tag') or b['t']}] {text}" + (f"\n{body[:3000]}" if body else ""))
            elif b["t"] == "eq":
                lines.append(_plain(b.get("html") or ""))
            elif text:
                lines.append(("- " if b.get("li") else "") + text)
    elif (src / "paper.zh.json").exists():
        for i, page in enumerate(json.loads((src / "paper.zh.json").read_text(encoding="utf-8"))["pages"], 1):
            lines.append(f"[第 {i} 页]")
            lines += [x["en"].strip() for x in page["blocks"] if (x.get("en") or "").strip()]
    if not lines:
        raise HTTPException(404, "这篇论文还没有可读的全文")
    return "\n\n".join(lines)[:MAX_PAPER_CHARS]


def _title(key: str) -> str:
    meta = sources(key) / "paper.meta.json"
    return (json.loads(meta.read_text(encoding="utf-8")).get("title") if meta.exists() else None) or key


GUIDE = """# 读论文《{title}》

用户在 CodeYun 读论文页读这篇论文，在右侧和你对话。用户消息里引用的原文片段是在论文里选中的文字。

- 论文全文（英文原文）：`paper.md`
{extra}
"""


@router.post("/{key}/chat/workdir")
def paper_chat_workdir(key: str, _u: User = Depends(get_current_active_superuser)) -> dict[str, Any]:
    """准备论文会话的工作目录，返回绝对路径。每次调用按最新全文刷新 paper.md。"""
    src = sources(key)
    work = src / "paper_chat"
    work.mkdir(parents=True, exist_ok=True)
    (work / "paper.md").write_text(paper_text(key), encoding="utf-8")
    extra = []
    extra.append(f"- 精选问答：`../paper_faq.json`（若存在）；回答重复问题前可查阅。用户要求保存 FAQ 时，通过 CodeYun 的 `backend.core.paper_research.paper_faq` 公共接口 `list_entries` / `save_entry` 维护（论文 key：`{key}`），不要直接覆盖整份文件。")
    if (src / "paper.pdf").exists():
        extra.append("- 原版 PDF：`../paper.pdf`")
    if (src / "paper_html").exists():
        extra.append("- 论文里的图片在 `../paper_html/` 下")
    meta = json.loads((src / "paper.meta.json").read_text(encoding="utf-8")) if (src / "paper.meta.json").exists() else {}
    if venue := meta.get("venue"):
        extra.append(f"- 正式发表于 {venue['name']}{'（Workshop）' if venue.get('workshop') else ''}（{venue.get('url', '')}）；论文页面读的是 arXiv v{meta.get('version', '?')}")
    elif meta.get("venue_checked"):
        extra.append(f"- 截至 {meta['venue_checked']} 未查到正式发表，只有 arXiv 预印本")
    guide = GUIDE.format(title=_title(key), extra="\n".join(extra))
    for name in ("CLAUDE.md", "AGENTS.md"):
        (work / name).write_text(guide, encoding="utf-8")
    return {"cwd": str(work.resolve()), "title": _title(key)}


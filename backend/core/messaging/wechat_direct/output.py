"""直连回复的输出：所有回复都经本地 qwen 改写——短回复轻量口语化，长回复转述；工程层核对后发出。

qwen 失败、超时或核对不过时不阻塞投递：短回复发去 Markdown 后的原文，长回复发截断原文。
"""
from __future__ import annotations

import re

from backend.core.messaging.wechat_delivery import split_wechat_text

FULL_PART_CHARS = 800


def extract_quote_text(text: str) -> tuple[str, str | None, str | None]:
    """A scoped historical text lookup; quoted code never becomes a delivery instruction."""
    lines, queries, fenced = [], [], False
    for line in text.splitlines():
        if line.lstrip().startswith('```'):
            fenced = not fenced
        if not fenced and line.strip().startswith('CODECLAW_QUOTE_TEXT:'):
            queries.append(line.strip().partition(':')[2].strip())
        else:
            lines.append(line)
    error = '须指定一条非空历史原文' if queries and (len(queries) != 1 or not queries[0]) else None
    return '\n'.join(lines).strip(), queries[0] if queries and not error else None, error
QWEN_MODEL = 'qwen3.5:4b-instruct'
QWEN_TIMEOUT_SECONDS = 5  # 超时即回退，不拖慢投递
SUMMARY_SLACK = 1.5  # 摘要可超出 summary_limit 的倍数
TRUNCATED_SUFFIX = '…'  # 回复末尾不加附注；全文仍可用 /full 查看
FAILURE_WORDS = ('失败', '未验证', '报错', '错误', '没做', '未完成', 'failed', 'error')
SUMMARY_SYSTEM = """你把 AI 助手的工作回复改写成一条微信消息。规则：
1. 只对原文做删减和改写，不添加原文没有的内容（包括原文没提到的名词、例子、结论、建议）。
2. 不写开场白和结束语，例如「已为你整理…」「以下是…」「主要内容如下」「全文已整理完毕」「如需…可随时…」；第一句就讲结论。
3. 讲清意思：结论是什么、有没有失败或没做完、需要对方做什么。
4. 路径、命令、文件名、链接、细碎数字一般省略，用大白话说明白即可；只有对方明确要，或者对方需要照着去操作时才写出来，写出来就原样照抄。
5. 按原文顺序写，用纯文本，不用 Markdown，可以用 1. 2. 编号。
6. 不超过 {limit} 字。
只输出改写后的消息。"""
SUMMARY_USER = '对方的提问：\n{question}\n\n助手回复原文：\n{raw}'
REWRITE_SYSTEM = """你把 AI 助手的一条简短回复改成自然口语的微信消息。规则：
1. 意思、事实、数字、名称、路径、链接都保持不变，不添加原文没有的内容，也不删掉结论、失败或需要对方做的事。
2. 只做轻量改写：去掉书面腔和格式符号，说得口语、简洁；原文已经很口语就基本照抄。
3. 不写开场白和结束语，用纯文本，不用 Markdown。
只输出改写后的消息。"""
REWRITE_SLACK = 1.3  # 改写结果最多比原文长这个倍数（至少可多 20 字），超出视为编造
_TRAIL = '，。、；：！？,.;:!?)）」』"\'`>]】'
_TOKEN_PATTERNS = [
    re.compile(r'https?://[^\s<>"\'，。）」]+'),                       # URL
    re.compile(r'[A-Za-z]:[\\/][^\s"\'<>|，。；）」]+'),               # Windows 路径
    re.compile(r'(?<![\w:/])(?:~|\.{1,2})?/[\w.\-~]+(?:/[\w.\-~]+)+'),  # POSIX 路径
    re.compile(r'\b[\w\-]+\.(?:[A-Za-z][A-Za-z0-9]{0,5})\b'),          # 文件名
    re.compile(r'\d{3,}'),                                               # 3 位以上数字
]


def qwen_summarize(system: str, user: str, *, timeout: float = QWEN_TIMEOUT_SECONDS) -> str:
    from backend.core.ai.chat import chat_with_provider
    response = chat_with_provider(provider_id='ollama', model=QWEN_MODEL, thinking=False, system_prompt=system,
                                  messages=[{'role': 'user', 'content': user}], timeout_seconds=timeout)
    return str(response.get('content') or '')


def checkable_tokens(text: str) -> list[str]:
    tokens = []
    for pattern in _TOKEN_PATTERNS:
        tokens += [m.group(0).rstrip(_TRAIL) for m in pattern.finditer(text)]
    return [t for t in tokens if t]


def fit_summary(summary: str, limit: int) -> str:
    """摘要允许到 1.5 倍 limit；更长时在该长度内的最后一个句子边界截断并加「…」。"""
    ceiling = int(limit * SUMMARY_SLACK)
    if len(summary) <= ceiling:
        return summary
    head = summary[:ceiling - 1]
    cut = max(head.rfind(mark) for mark in '。！？!?；;\n')
    return (head[:cut + 1] if cut >= ceiling // 3 else head).rstrip() + '…'


NOVEL_NOUN_MIN = 4        # 防编造：原文和提问里都没有的名词至少这么多个……
NOVEL_NOUN_RATIO = 0.2    # ……且占摘要名词的这个比例以上，才判为编造（实测正常摘要约 15%、3 个新词）


def novel_nouns(summary: str, source: str) -> tuple[list[str], int]:
    """摘要里 2 字以上的中文名词中，原文/提问没有出现的部分；返回 (新名词, 名词总数)。无 jieba 时不检查。"""
    try:
        import jieba
        import jieba.posseg as posseg
    except ImportError:
        return [], 0
    jieba.setLogLevel(60)
    nouns = [w.word for w in posseg.cut(summary)
             if w.flag.startswith('n') and len(w.word) >= 2 and re.fullmatch(r'[一-鿿]+', w.word)]
    return [n for n in dict.fromkeys(nouns) if n not in source], len(set(nouns))


def verify_summary(summary: str, raw: str, *, question: str = '') -> str | None:
    """返回不通过的原因；通过返回 None。"""
    if not summary.strip():
        return '摘要为空'
    missing = [t for t in checkable_tokens(summary) if t not in raw]
    if missing:
        return '摘要含原文没有的内容：' + '、'.join(missing[:5])
    novel, total = novel_nouns(summary, raw + question)
    if len(novel) >= NOVEL_NOUN_MIN and len(novel) >= total * NOVEL_NOUN_RATIO:
        return '摘要含较多原文没有的说法：' + '、'.join(novel[:5])
    lowered_raw, lowered = raw.lower(), summary.lower()
    if any(w in lowered_raw for w in FAILURE_WORDS) and not any(w in lowered for w in FAILURE_WORDS):
        return '原文有失败/未完成的意思，摘要没有体现'
    return None


_FENCE = re.compile(r'^\s*```')
_TABLE_RULE = re.compile(r'^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$')
_HR = re.compile(r'^\s*(?:-{3,}|\*{3,}|_{3,})\s*$')
_HEADING = re.compile(r'^(\s{0,3})#{1,6}\s+')
_LIST = re.compile(r'^(\s*)[-*+]\s+')
_BOLD_STARS = re.compile(r'\*\*(?=\S)(.+?)(?<=\S)\*\*')
# __粗体__ 只在内容含空白或非 ASCII 时处理，避免误伤 __init__ 这类标识符
_BOLD_UNDERSCORES = re.compile(r'(?<![A-Za-z0-9_])__(?=\S)([^_\n]*?[^\x00-\x7f\s][^_\n]*?|[^_\n]*?\s[^_\n]*?)'
                               r'(?<=\S)__(?![A-Za-z0-9_])')
_INLINE_CODE = re.compile(r'`([^`\n]+)`')
_LINK = re.compile(r'\[([^\]\n]+)\]\(([^)\s]+)\)')


def _plain_line(line: str) -> str:
    if line.lstrip().startswith('|') and line.rstrip().endswith('|'):
        cells = [c.strip() for c in line.strip().strip('|').split('|')]
        line = '　'.join(cells)
    line = _HEADING.sub(r'\1', line)
    line = _LIST.sub(r'\1• ', line)
    line = _LINK.sub(r'\1 \2', line)
    line = _INLINE_CODE.sub(r'\1', line)
    line = _BOLD_STARS.sub(r'\1', line)
    return _BOLD_UNDERSCORES.sub(r'\1', line)


def plain_text(text: str) -> str:
    """轻量 Markdown 纯文本化：微信不渲染 Markdown。代码块只去围栏、内容原样保留。"""
    lines, in_code = [], False
    for line in text.split('\n'):
        if _FENCE.match(line):
            in_code = not in_code
            continue
        if in_code:
            lines.append(line)
        elif not (_TABLE_RULE.match(line) or _HR.match(line)):
            lines.append(_plain_line(line))
    return '\n'.join(lines).strip()


_LEADING_COURTESY = re.compile(r'^(?:(?:好的|当然|没问题|好)[，,！!。:：]\s*|以下是[^。！？\n：:]{0,30}[：:]\s*)')
_COURTESY_SENTENCE = re.compile(
    r'希望.{0,12}(?:帮助|有用|帮到)|如(?:有|果有)?(?:任何|其他|其它)?(?:问题|疑问|需要).{0,12}(?:随时|告诉|联系|找我|提出)'
    r'|如果(?:你|您)?(?:还)?(?:需要|想).{0,20}(?:告诉我|随时|联系)|随时(?:告诉|联系|找)我|欢迎(?:继续)?(?:提问|追问)'
    r'|已按(?:你的)?要求|为(?:你|您)(?:整理|总结|梳理)|(?:整理|总结|梳理)(?:了|如下)|(?:主要)?内容如下|如下[：:]\s*$'
    r'|(?:全文|内容)已(?:整理|总结)完|可(?:以)?随时(?:发|查看|找|联系|告诉|阅读)|如需(?:更多|详细|全文|进一步|了解|查看)')
_SENTENCE = re.compile(r'[^。！？!?\n]+[。！？!?]*\n?')


def strip_courtesy(summary: str, raw: str) -> str:
    """删掉摘要开头/结尾原文没有的客套话（整句），而不是整条退回截断。"""
    text = summary.strip()
    for _ in range(6):
        head = _LEADING_COURTESY.match(text)
        if head and head.group(0).strip() not in raw:
            text = text[head.end():].lstrip()
            continue
        sentences = _SENTENCE.findall(text)
        if sentences and _COURTESY_SENTENCE.search(sentences[0]) and sentences[0].strip() not in raw:
            text = ''.join(sentences[1:]).lstrip()
            continue
        if sentences and _COURTESY_SENTENCE.search(sentences[-1]) and sentences[-1].strip() not in raw:
            text = ''.join(sentences[:-1]).rstrip()
            continue
        break
    return text


def rewrite_reply(raw: str, *, question: str, summarize=qwen_summarize) -> dict:
    """短回复（已纯文本化）的轻量改写；失败、超时或核对不过时发原文。"""
    try:
        text = summarize(REWRITE_SYSTEM, SUMMARY_USER.format(question=question, raw=raw),
                         timeout=QWEN_TIMEOUT_SECONDS).strip()
        text = strip_courtesy(plain_text(text), raw)
        reason = verify_summary(text, raw, question=question)
        dropped = [t for t in checkable_tokens(raw) if t not in text]
        if reason is None and dropped:  # 短回复里的路径、链接、数字等事实必须原样保留
            reason = '改写丢了原文的：' + '、'.join(dropped[:5])
        if reason is None and len(text) > max(len(raw) * REWRITE_SLACK, len(raw) + 20):
            reason = '改写比原文长太多'
    except Exception as exc:
        text, reason = '', f'改写失败：{type(exc).__name__}: {exc}'[:300]
    if reason is None:
        return {'mode': 'rewrite', 'text': text, 'reason': ''}
    return {'mode': 'raw', 'text': raw, 'reason': reason}


def render_reply(raw: str, *, limit: int, question: str, summarize=qwen_summarize, rewrite: bool = True) -> dict:
    """{'mode': raw|rewrite|summary|truncated, 'text': 实际发出的文本, 'reason': 未改写/截断原因}。

    原文、改写都先纯文本化；改写再去掉首尾客套话。rewrite=False（按群关闭）时不调用 qwen。
    """
    raw = plain_text(raw)
    if len(raw) <= limit:
        if not rewrite or not raw:
            return {'mode': 'raw', 'text': raw, 'reason': ''}
        return rewrite_reply(raw, question=question, summarize=summarize)
    if not rewrite:
        # 关闭转述表示保留原文；调用方已有分段发送能力，不能截掉用户索要的列表或链接。
        return {'mode': 'raw', 'text': raw, 'reason': ''}
    try:
        summary = summarize(SUMMARY_SYSTEM.format(limit=limit), SUMMARY_USER.format(question=question, raw=raw),
                            timeout=QWEN_TIMEOUT_SECONDS).strip()
        summary = fit_summary(strip_courtesy(plain_text(summary), raw), limit)
        reason = verify_summary(summary, raw, question=question)
    except Exception as exc:
        summary, reason = '', f'转述失败：{type(exc).__name__}: {exc}'[:300]
    if reason is None:
        return {'mode': 'summary', 'text': summary, 'reason': ''}
    return {'mode': 'truncated', 'text': raw[:limit] + TRUNCATED_SUFFIX, 'reason': reason}


def full_parts(raw: str) -> list[str]:
    """/full：原文纯文本化后按 800 字无损切分。"""
    return split_wechat_text(plain_text(raw), FULL_PART_CHARS)

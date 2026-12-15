"""Continuous per-chat goals that advance research or engineering work while idle.

Normal messages always take priority: the worker only queues a goal round when
the chat has no running turn and no queued reply. Each round ends with one
protocol line, either ``CODECLAW_GOAL_CONTINUE: <next step>`` to keep going with
a concrete next step, or ``CODECLAW_GOAL_DONE`` to stop. A hard round limit and
a minimum interval bound the cost even if the model never emits either marker.
"""
from __future__ import annotations

GOAL_INSTRUCTION_PREFIX = '[持续目标轮次]'
CONTINUE_MARKER = 'CODECLAW_GOAL_CONTINUE:'
DONE_MARKER = 'CODECLAW_GOAL_DONE'


def render_instruction(goal: dict) -> str:
    """Prompt for one goal round; the protocol line is consumed by the worker."""
    rounds = int(goal.get('rounds') or 0) + 1
    limit = int(goal.get('max_rounds') or 10)
    next_step = (goal.get('next_instruction') or '').strip() or '选择目标中最重要且可验证的一项继续推进'
    return '\n'.join([
        GOAL_INSTRUCTION_PREFIX,
        f'持续目标（第 {rounds}/{limit} 轮）：{goal["objective"]}',
        f'本轮聚焦：{next_step}',
        '要求：先核对现有实现和测试，只做可验证的实际改动；改完必须运行项目自带测试；'
        '没有真实进展就不要宣称完成，也不要把计划写成已完成。',
        '结束时在正文最后单独一行给出：',
        f'- 还有后续可做项：{CONTINUE_MARKER} <下一轮具体任务>',
        f'- 目标已全部完成：{DONE_MARKER}',
        '这两行由工程消费并从正文移除，不要解释它们。',
    ])


def consume_outcome(text: str) -> tuple[str, dict | None]:
    """Strip protocol lines, returning (body, {'done': True} | {'next': str} | None)."""
    if not text:
        return text, None
    outcome = None
    kept = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith(DONE_MARKER):
            outcome = {'done': True}
            continue
        if stripped.startswith(CONTINUE_MARKER):
            outcome = {'next': stripped[len(CONTINUE_MARKER):].strip()}
            continue
        kept.append(line)
    return '\n'.join(kept).strip(), outcome

"""Pure native-Plate conversation model for project-graph documents.

A conversation is a normal Plate element tree; rich blocks always live in
``children`` and are never serialized into metadata::

    CONVERSATION{id, conversationId, title, collapsed, children: [
        TURN{id, roundId, children: [QUESTION{children}, ANSWER{aiTaskId, application, sessionId?, children}...]},
        ...,
        DRAFT{children: [empty paragraph]},
    ]}

All functions are pure: inputs are never mutated, and ids are derived from
caller seeds so CAS retries stay idempotent.
"""

from __future__ import annotations

import copy
import uuid
from typing import Any, Iterable

CONVERSATION = "codeyun-conversation"
"""Plate element type of the conversation container."""
TURN = "codeyun-conversation-turn"
"""Plate element type of one question round."""
QUESTION = "codeyun-conversation-question"
"""Plate element type holding the original question blocks."""
ANSWER = "codeyun-conversation-answer"
"""Plate element type holding one agent's reply blocks."""
DRAFT = "codeyun-conversation-draft"
"""Plate element type of the single trailing editable draft."""

TITLE_MAX_CHARS = 40
_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "https://code4101.com/codeyun/conversation")

Block = dict[str, Any]


def stable_id(seed: str, kind: str) -> str:
    """Return a deterministic id for ``kind`` derived from caller ``seed``."""
    return str(uuid.uuid5(_NAMESPACE, f"{kind}:{seed}"))


def _empty_paragraph() -> Block:
    return {"type": "p", "children": [{"text": ""}]}


def _blocks(blocks: Iterable[Block] | None) -> list[Block]:
    copied = [copy.deepcopy(block) for block in blocks or []]
    return copied or [_empty_paragraph()]


def _text(node: Any) -> str:
    if isinstance(node, dict):
        if isinstance(node.get("text"), str):
            return node["text"]
        return "".join(_text(child) for child in node.get("children") or [])
    if isinstance(node, list):
        return " ".join(part for part in (_text(item) for item in node) if part)
    return ""


def default_title(question_blocks: Iterable[Block] | None) -> str:
    """Return a compact header title from the first non-empty question block."""
    for block in question_blocks or []:
        text = " ".join(_text(block).split())
        if text:
            return text if len(text) <= TITLE_MAX_CHARS else text[: TITLE_MAX_CHARS - 1] + "…"
    return "对话"


def _draft(seed: str) -> Block:
    return {"type": DRAFT, "id": stable_id(seed, "draft"), "children": [_empty_paragraph()]}


def _turn(question_blocks: Iterable[Block] | None, seed: str) -> Block:
    return {
        "type": TURN,
        "id": stable_id(seed, "turn"),
        "roundId": stable_id(seed, "round"),
        "children": [
            {"type": QUESTION, "id": stable_id(seed, "question"), "children": _blocks(question_blocks)}
        ],
    }


def make_conversation(question_blocks: Iterable[Block], seed: str, title: str | None = None) -> Block:
    """Create a conversation with one turn for ``question_blocks`` and a trailing empty draft.

    The first turn's ``roundId`` equals ``stable_id(seed, "round")``.
    """
    question_blocks = list(question_blocks or [])
    conversation_id = stable_id(seed, "conversation")
    return {
        "type": CONVERSATION,
        "id": conversation_id,
        "conversationId": conversation_id,
        "title": title or default_title(question_blocks),
        "collapsed": False,
        "children": [_turn(question_blocks, seed), _draft(seed)],
    }


def turns(conversation: Block) -> list[Block]:
    """Return the conversation's TURN elements in order (live references, do not mutate)."""
    return [child for child in conversation.get("children") or [] if isinstance(child, dict) and child.get("type") == TURN]


def question_of(turn: Block) -> Block | None:
    """Return the QUESTION element of ``turn``, or ``None`` if absent."""
    return next((child for child in turn.get("children") or [] if child.get("type") == QUESTION), None)


def append_turn(conversation: Block, question_blocks: Iterable[Block], seed: str) -> Block:
    """Return a copy with a new turn for round ``seed`` and exactly one fresh draft last.

    Existing drafts are dropped (the caller moved their blocks into
    ``question_blocks``). Repeating the same ``seed`` returns an unchanged copy.
    """
    result = copy.deepcopy(conversation)
    round_id = stable_id(seed, "round")
    if any(turn.get("roundId") == round_id for turn in turns(result)):
        return result
    children = [child for child in result.get("children") or [] if child.get("type") != DRAFT]
    result["children"] = [*children, _turn(question_blocks, seed), _draft(seed)]
    return result


def _has_task(node: Any, task_id: str) -> bool:
    if isinstance(node, dict):
        if node.get("aiTaskId") == task_id:
            return True
        return any(_has_task(child, task_id) for child in node.get("children") or [])
    return False


def append_answer(
    conversation: Block,
    round_id: str,
    task_id: str,
    application: str,
    answer_blocks: Iterable[Block],
    session_id: str = "",
) -> Block:
    """Return a copy with an ANSWER for ``task_id`` appended to the turn ``round_id``.

    ``session_id`` is the native agent session (Claude Code / Codex) that
    produced the answer; it is stored as ``sessionId`` so a follow-up can
    resume that session (see ``latest_session``).

    Retries with an already-present ``task_id`` (anywhere in the tree) return an
    unchanged copy. Drafts and other turns are preserved. Raises ``ValueError``
    when the round does not exist.
    """
    result = copy.deepcopy(conversation)
    turn = next((turn for turn in turns(result) if turn.get("roundId") == round_id), None)
    if turn is None:
        raise ValueError(f"conversation round not found: {round_id}")
    if _has_task(result, task_id):
        return result
    answer = {
        "type": ANSWER,
        "id": stable_id(task_id, "answer"),
        "aiTaskId": task_id,
        "application": application,
        "children": _blocks(answer_blocks),
    }
    if session_id:
        answer["sessionId"] = session_id
    turn.setdefault("children", []).append(answer)
    return result


def latest_session(conversation: Block) -> dict[str, str] | None:
    """Return ``{sessionId, application, roundId}`` of the last answer that recorded a session.

    Later turns win; within a turn the last answer wins. ``None`` when no
    answer carries a ``sessionId``.
    """
    found = None
    for turn in turns(conversation):
        for child in turn.get("children") or []:
            if isinstance(child, dict) and child.get("type") == ANSWER and child.get("sessionId"):
                found = {"sessionId": str(child["sessionId"]), "application": str(child.get("application") or ""),
                         "roundId": str(turn.get("roundId") or "")}
    return found


def history_blocks(conversation: Block, before_round_id: str | None = None) -> list[Block]:
    """Return copied QUESTION/ANSWER elements of turns preceding ``before_round_id``.

    If ``before_round_id`` is ``None``, all turns are history. An unknown
    explicit round raises ``ValueError`` rather than exposing later turns.
    """
    history: list[Block] = []
    if before_round_id is not None and not any(turn.get("roundId") == before_round_id for turn in turns(conversation)):
        raise ValueError(f"conversation round not found: {before_round_id}")
    for turn in turns(conversation):
        if turn.get("roundId") == before_round_id:
            break
        history.extend(
            copy.deepcopy(child) for child in turn.get("children") or [] if child.get("type") in (QUESTION, ANSWER)
        )
    return history

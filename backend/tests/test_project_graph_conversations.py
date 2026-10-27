import copy

import pytest

from backend.core.project_graph import conversations as conv


def _p(text, **marks):
    return {"type": "p", "children": [{"text": text, **marks}]}


RICH = [
    {"type": "h2", "id": "h-1", "custom": {"x": 1}, "children": [{"text": "标题", "bold": True}]},
    {"type": "img", "id": "img-1", "url": "https://example.com/a.png", "width": 320, "children": [{"text": ""}]},
]


def test_make_is_deterministic_and_preserves_rich_blocks():
    blocks = copy.deepcopy(RICH)
    a = conv.make_conversation(blocks, "seed-1")
    b = conv.make_conversation(blocks, "seed-1")
    assert a == b
    assert blocks == RICH
    assert a["type"] == conv.CONVERSATION and a["collapsed"] is False
    assert a["conversationId"] == a["id"]
    assert a["title"] == "标题"
    [turn] = conv.turns(a)
    assert turn["roundId"] == conv.stable_id("seed-1", "round")
    assert conv.question_of(turn)["children"] == RICH
    assert conv.question_of(turn)["children"] is not blocks
    assert a["children"][-1]["type"] == conv.DRAFT
    assert conv.make_conversation(blocks, "seed-2")["id"] != a["id"]


def test_title_truncated_and_explicit():
    long = conv.make_conversation([_p("字" * 100)], "s")
    assert len(long["title"]) == conv.TITLE_MAX_CHARS and long["title"].endswith("…")
    assert conv.make_conversation([_p("x")], "s", title="自定义")["title"] == "自定义"


def test_multi_agent_answers_same_turn_idempotent_without_mutation():
    c = conv.make_conversation([_p("问")], "r1")
    round_id = conv.turns(c)[0]["roundId"]
    snapshot = copy.deepcopy(c)
    c1 = conv.append_answer(c, round_id, "task-a", "codex", RICH)
    assert c == snapshot
    c2 = conv.append_answer(c1, round_id, "task-b", "cc", [_p("b")])
    assert conv.append_answer(c2, round_id, "task-a", "codex", [_p("retry")]) == c2
    answers = conv.turns(c2)[0]["children"][1:]
    assert [(a["aiTaskId"], a["application"]) for a in answers] == [("task-a", "codex"), ("task-b", "cc")]
    assert answers[0]["children"] == RICH
    assert answers[0]["id"] == conv.stable_id("task-a", "answer")
    assert len(conv.turns(c2)) == 1


def test_consecutive_turns_history_and_single_draft():
    c = conv.make_conversation([_p("q1")], "r1")
    r1 = conv.turns(c)[0]["roundId"]
    c = conv.append_answer(c, r1, "t1", "codex", [_p("a1")])
    c["children"][-1]["children"] = [_p("draft text", italic=True)]
    snapshot = copy.deepcopy(c)
    c2 = conv.append_turn(c, [_p("draft text", italic=True)], "r2")
    assert c == snapshot
    assert conv.append_turn(c2, [_p("other")], "r2") == c2
    drafts = [x for x in c2["children"] if x["type"] == conv.DRAFT]
    assert len(drafts) == 1 and c2["children"][-1] is drafts[0]
    assert drafts[0]["children"] == [{"type": "p", "children": [{"text": ""}]}]
    r2 = conv.turns(c2)[1]["roundId"]
    assert conv.question_of(conv.turns(c2)[1])["children"] == [_p("draft text", italic=True)]
    history = conv.history_blocks(c2, r2)
    assert [h["type"] for h in history] == [conv.QUESTION, conv.ANSWER]
    assert history[1]["children"] == [_p("a1")]
    history[0]["children"].clear()
    assert conv.question_of(conv.turns(c2)[0])["children"] == [_p("q1")]
    assert conv.history_blocks(c2, r1) == []


def test_answer_preserves_draft_edits_and_unknown_fields():
    c = conv.make_conversation([_p("q1")], "r1")
    c["extra"] = {"keep": True}
    c = conv.append_turn(c, [_p("q2")], "r2")
    c["children"][-1]["children"] = [_p("正在编辑")]
    r1 = conv.turns(c)[0]["roundId"]
    out = conv.append_answer(c, r1, "late-task", "ds", [_p("late")])
    assert out["extra"] == {"keep": True}
    assert out["children"][-1] == c["children"][-1]
    assert conv.turns(out)[1] == conv.turns(c)[1]
    assert len(conv.turns(out)) == 2


def test_nonexistent_round_raises():
    c = conv.make_conversation([_p("q")], "r1")
    with pytest.raises(ValueError):
        conv.append_answer(c, "missing", "t", "codex", [_p("a")])

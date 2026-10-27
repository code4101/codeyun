import copy

from backend.core.project_graph import conversations as model
from backend.core.project_graph.agent_content import find_mentions, claim_key, apply_reply, reply_blocks
from backend.core.project_graph.conversation_content import prepare_conversations, history_for
from backend.core.project_graph.agent_readiness import source_fingerprint


def p(text, identity):
    return {'type': 'p', 'id': identity, 'children': [{'text': text}]}


def task(mention, identity='a' * 32):
    return {**mention, 'nodeId': 'n', 'id': identity, 'claimKey': claim_key('n', mention)}


def test_prepare_preserves_claim_and_question_and_untouched_neighbors():
    blocks = [p('1、问题 @cc', 'q'), p('2、其他笔记', 'other')]
    before = copy.deepcopy(blocks)
    mention = find_mentions({'details': blocks})[0]
    prepared = prepare_conversations(blocks, 'n')
    assert blocks == before
    assert prepared[0]['type'] == model.CONVERSATION and prepared[1] == before[1]
    assert model.question_of(model.turns(prepared[0])[0])['children'] == [before[0]]
    after = find_mentions({'details': prepared})[0]
    assert after['sourceHash'] == mention['sourceHash']
    assert claim_key('n', after) == claim_key('n', mention)
    assert prepare_conversations(prepared, 'n') == prepared


def test_date_heading_stays_outside_the_claimed_conversation():
    heading = {'type': 'h2', 'id': 'date', 'children': [{'text': '日期章节'}]}
    blocks = [heading, p('普通问题 @cc', 'q')]
    before = find_mentions({'details': blocks})[0]
    prepared = prepare_conversations(blocks, 'n')
    assert prepared[0] == heading
    assert prepared[1]['type'] == model.CONVERSATION
    assert model.question_of(model.turns(prepared[1])[0])['children'] == blocks[1:]
    assert find_mentions({'details': prepared})[0]['sourceHash'] == before['sourceHash']


def test_multi_agent_reply_and_followup_are_separate_rounds_with_stable_claims():
    original = {'details': [p('1、问题 @cc 和 @cx', 'q')]}
    first, second = [task(m, c * 32) for m, c in zip(find_mentions(original), ['a', 'b'])]
    after = apply_reply(original, first, reply_blocks(first['id'], {'summary': '第一答', 'details': '完整说明'}))
    remaining = find_mentions(after)
    assert len(remaining) == 1 and remaining[0]['sourceHash'] == second['sourceHash']
    assert claim_key('n', remaining[0]) == second['claimKey']
    assert apply_reply(after, first, reply_blocks(first['id'], {'summary': '重复'})) == after
    after = apply_reply(after, second, reply_blocks(second['id'], {'summary': '第二答'}))
    conversation = after['details'][0]
    assert len(model.turns(conversation)) == 1
    assert len(model.turns(conversation)[0]['children']) == 3
    conversation['children'][-1]['children'] = [p('继续追问 @cc', 'followup')]
    next_blocks = prepare_conversations(after['details'], 'n')
    followup = find_mentions({'details': next_blocks})[0]
    assert len(model.turns(next_blocks[0])) == 2
    history = history_for({'details': next_blocks}, task(followup))
    assert [b['type'] for b in history] == [model.QUESTION, model.ANSWER, model.ANSWER]
    assert '第一答' in str(history) and '第二答' in str(history)
    assert '继续追问' not in str(history)


def test_reply_preserves_new_draft_and_other_questions():
    blocks = prepare_conversations([p('1、问题 @cc', 'q'), p('2、后续笔记', 'later')], 'n')
    pending = task(find_mentions({'details': blocks})[0])
    blocks[0]['children'][-1]['children'] = [p('尚未提交的新草稿', 'draft')]
    result = apply_reply({'details': blocks}, pending, reply_blocks(pending['id'], {'summary': '回答'}))
    assert result['details'][0]['children'][-1]['children'] == [p('尚未提交的新草稿', 'draft')]
    assert result['details'][1] == blocks[1]


def test_preparation_and_answer_do_not_restart_the_quiet_gate():
    blocks = [p('1、问题 @cc', 'q')]
    prepared = prepare_conversations(blocks, 'n')
    before = source_fingerprint({'details': blocks, 'revision': 1})
    assert source_fingerprint({'details': prepared, 'revision': 2}) == before
    pending = task(find_mentions({'details': prepared})[0])
    after = apply_reply({'details': prepared}, pending, reply_blocks(pending['id'], {'summary': '回答'}))
    assert source_fingerprint({'details': after['details'], 'revision': 3}) == before


def test_conversation_title_drops_entry_markers_but_question_keeps_source():
    blocks = [p('1、  +、标题问题 @cc', 'q')]
    prepared = prepare_conversations(blocks, 'n')
    assert prepared[0]['title'] == '标题问题'
    assert model.question_of(model.turns(prepared[0])[0])['children'] == blocks

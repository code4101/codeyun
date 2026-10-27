import copy

from backend.core.project_graph.document_organize import COLLAPSE, organize_entries


def p(text, identity=None, **extra):
    block = {'type': 'p', 'children': [{'text': text}], **extra}
    if identity:
        block['id'] = identity
    return block


def test_sections_renumber_and_fold_body_without_mutating_input():
    source = [{'type': 'h2', 'children': [{'text': 'A'}]},
              p('3、first', 'f'), p('body'), p('7、second'),
              {'type': 'h2', 'children': [{'text': 'B'}]}, p('5、third'), p('+、extra'), p('more')]
    before = copy.deepcopy(source)
    result = organize_entries(source)
    assert source == before
    blocks = result.blocks
    assert blocks[1] == {'type': COLLAPSE, 'title': '1、first', 'collapsed': True, 'id': 'f', 'children': [p('body')]}
    assert blocks[2] == p('2、second')
    assert blocks[4] == p('1、third')
    assert blocks[5]['title'] == '2、extra' and blocks[5]['children'] == [p('more')]
    assert result.organized == 4 and result.skipped == []


def test_rich_summary_images_and_formatting_are_kept():
    summary = {'type': 'p', 'id': 's', 'children': [{'text': '1', 'bold': True}, {'text': '2、看 '},
                                                    {'type': 'a', 'url': 'https://x', 'children': [{'text': '链接'}]}]}
    image = {'type': 'img', 'id': 'i', 'url': 'data:image/png;base64,AA', 'children': [{'text': ''}]}
    table = {'type': 'table', 'children': [{'type': 'tr', 'children': [{'type': 'td', 'children': [p('1、cell')]}]}]}
    blocks = organize_entries([summary, image, table]).blocks
    assert len(blocks) == 1 and blocks[0]['title'] == '1、看 链接'
    first = blocks[0]['children'][0]
    assert first['id'] == 's' and first['children'][0] == {'text': '1', 'bold': True}
    assert first['children'][1]['text'] == '、看 ' and first['children'][2]['type'] == 'a'
    assert blocks[0]['children'][1:] == [image, table]


def test_existing_collapse_keeps_state_and_takes_following_body():
    existing = {'type': COLLAPSE, 'id': 'c', 'title': '4、old', 'collapsed': False,
                'children': [p('kept'), {'type': COLLAPSE, 'title': 'inner', 'collapsed': True, 'children': [p('x')]}]}
    blocks = organize_entries([existing, p('later')]).blocks
    assert blocks == [{**existing, 'title': '1、old', 'children': existing['children'] + [p('later')]}]


def test_lists_tables_and_code_are_not_entries():
    source = [p('1、list', listStyleType='decimal', indent=1),
              {'type': 'code_block', 'children': [{'type': 'code_line', 'children': [{'text': '2、x'}]}]},
              p('plain')]
    result = organize_entries(source)
    assert result.blocks == source and result.organized == 0


def test_pending_mentions_are_skipped_unchanged_but_counted():
    source = [p('1、done'), p('answer'), p('5、ask', 'q'), p('@cc 请处理'), p('3、after'), p('tail')]
    result = organize_entries(source)
    assert result.skipped == [2]
    assert result.blocks[1:3] == source[2:4]
    assert result.blocks[3]['title'] == '3、after'


def test_consumed_mentions_and_code_mentions_do_not_block():
    source = [p('1、ask'), p('cc 已处理'), {'type': 'p', 'children': [{'text': '@cc', 'code': True}]}]
    result = organize_entries(source)
    assert result.skipped == [] and result.blocks[0]['type'] == COLLAPSE


def test_manual_organization_keeps_reply_with_owning_user_entry():
    reply = [p('+、answer', aiTaskId='t'),
             {'type': COLLAPSE, 'title': 'AI 处理详情', 'collapsed': True, 'aiTaskId': 't', 'children': [p('d', aiTaskId='t')]}]
    blocks = organize_entries([p('1、q'), *reply, p('user note')]).blocks
    assert len(blocks) == 1 and blocks[0]['title'] == '1、q'
    assert blocks[0]['children'] == [*reply, p('user note')]


def test_idempotent():
    source = [{'type': 'h1', 'children': [{'text': 'S'}]}, p('2、a'), p('b'), p('9、c'),
              p('+、d', 'x'), {'type': 'img', 'url': 'u', 'children': [{'text': ''}]}]
    once = organize_entries(source)
    twice = organize_entries(once.blocks)
    assert twice.blocks == once.blocks and twice.organized == 0


def test_only_organizes_covering_entries_without_renumbering():
    source = [p('1、a'), p('a body'), p('5、b'), p('b body'), p('7、c'), p('c body')]
    result = organize_entries(source, only=[3])
    assert result.blocks[:2] == source[:2] and result.blocks[3:] == source[4:]
    assert result.blocks[2]['title'] == '5、b' and result.organized == 1

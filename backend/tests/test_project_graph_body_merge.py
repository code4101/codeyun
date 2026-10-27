import copy

import pytest

from backend.core.project_graph.merge import MergeConflict, merge_prg
from backend.core.project_graph.codec import import_prg
from test_project_graph_merge import archive, node


def body(*paragraphs):
    return [{'type': 'p', 'children': [{'text': text}]} for text in paragraphs]


def merged(base, mine, theirs):
    return import_prg(merge_prg(*[archive([node('a', '标题', details=value)])
                                for value in (base, mine, theirs)]))['a']['details']


def test_different_paragraphs_and_same_leaf_disjoint_spans():
    assert merged(body('甲', '乙'), body('甲修改', '乙'), body('甲', '乙修改')) == body('甲修改', '乙修改')
    assert merged(body('今天学习，明天复习'), body('今天认真学习，明天复习'),
                  body('今天学习，明天及时复习')) == body('今天认真学习，明天及时复习')


def test_paragraph_insertion_deletion_and_independent_edit():
    assert merged(body('甲', '乙'), body('新增', '甲', '乙'), body('甲', '乙修改')) == body('新增', '甲', '乙修改')
    assert merged(body('甲', '乙'), body('乙'), body('甲', '乙修改')) == body('乙修改')
    assert merged(body('甲'), body('新增甲', '甲'), body('新增乙', '甲')) == body('新增甲', '新增乙', '甲')


def test_formatting_and_text_changes_are_independent():
    base = body('正文')
    mine, theirs = copy.deepcopy(base), body('完整正文')
    mine[0]['children'][0]['bold'] = True
    expected = body('完整正文')
    expected[0]['children'][0]['bold'] = True
    assert merged(base, mine, theirs) == expected


def test_overlapping_text_or_delete_edited_paragraph_is_a_specific_conflict():
    with pytest.raises(MergeConflict, match='details'):
        merged(body('正文'), body('本地正文'), body('远端正文'))
    with pytest.raises(MergeConflict, match='details'):
        merged(body('甲', '乙'), body('乙'), body('甲修改', '乙'))

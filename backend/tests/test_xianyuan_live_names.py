"""Pure identity projection: live config keys must use current-client text."""
import pytest
import json
from pathlib import Path

from backend.core.fanxiu.instrumentation.xianyuan_atlas import resolve_xianyuan_names
from backend.core.fanxiu.instrumentation.runtime_memory import FanxiuRuntimeMemoryError
from backend.core.fanxiu.data_annotation.ocr_spatial import find_text_matches


def test_real_vertical_title_preserves_exact_recipient():
    tokens = json.loads((Path(__file__).parent/'fixtures/fanxiu_npc_vertical_name.json').read_text(encoding='utf-8'))
    found = find_text_matches(tokens, '炎帝萧炎')
    assert len(found) == 1
    assert found[0].box == {'x': 714.0, 'y': 284.0, 'w': 39.0, 'h': 166.0}
    assert not find_text_matches(tokens, '雅妃')


def test_current_client_names_preserve_npc_identity():
    identities = {4005: {'name_lang_id': 179914}, 4013: {'name_lang_id': 207059}}
    localized = {'complete': True, 'source': 'LuaLocalization.LangTable',
                 'texts_by_id': {179914: '炎帝萧炎', 207059: '雅妃'}}
    result = resolve_xianyuan_names(identities, localized)
    assert result[4005]['name'] == '炎帝萧炎'
    assert result[4013]['name'] == '雅妃'
    assert set(result) == set(identities)
    assert result[4005]['name_lang_id'] == 179914
    assert identities == {4005: {'name_lang_id': 179914}, 4013: {'name_lang_id': 207059}}


@pytest.mark.parametrize('complete,source,texts', [
    (False, 'LuaLocalization.LangTable', {179914: '炎帝萧炎'}),
    (True, 'exported_lang', {179914: '加斗技伤害'}),
    (True, 'LuaLocalization.LangTable', {}),
    (True, 'LuaLocalization.LangTable', {179914: ' '}),
    (True, 'LuaLocalization.LangTable', {179914: None}),
])
def test_unproven_navigation_name_fails_closed(complete, source, texts):
    with pytest.raises(FanxiuRuntimeMemoryError):
        resolve_xianyuan_names({4005: {'name_lang_id': 179914}},
            {'complete': complete, 'source': source, 'texts_by_id': texts})


@pytest.mark.parametrize('key', [None, 0, -1, True])
def test_invalid_name_key_cannot_become_an_identity(key):
    with pytest.raises(FanxiuRuntimeMemoryError):
        resolve_xianyuan_names({4005: {'name_lang_id': key}},
            {'complete': True, 'source': 'LuaLocalization.LangTable',
             'texts_by_id': {key: '不可采信'}})

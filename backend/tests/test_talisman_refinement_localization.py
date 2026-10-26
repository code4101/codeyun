"""Pure name-key joins from the real ID77/54399 client observation."""
import pytest

from backend.core.fanxiu.instrumentation.magic_treasure import resolve_talisman_refinement_names
from backend.core.fanxiu.instrumentation.runtime_memory import FanxiuRuntimeMemoryError


def localization(texts=None, **overrides):
    return {'complete': True, 'source': 'LuaLocalization.LangTable',
            'texts_by_id': {54399: '璃水珠'} if texts is None else texts, **overrides}


def test_live_name_join_preserves_candidate_and_spend_permissions():
    candidate = {'talisman_id': 77, 'name': 54399, 'stage': 47,
                 'material_id': 4400029, 'cost': 1, 'available': 4, 'bag': '古宝'}
    result = resolve_talisman_refinement_names([candidate], localization())[0]
    assert result == {**candidate, 'name': '璃水珠', 'name_key': 54399,
                      'name_source': 'LuaLocalization.LangTable'}
    assert candidate['name'] == 54399


@pytest.mark.parametrize('facts', [
    localization(source='exported_language'),
    localization(complete=False),
    localization({}),
    localization({54399: ''}),
    localization({54399: None}),
])
def test_missing_or_wrong_source_never_falls_back_to_exported_name(facts):
    with pytest.raises(FanxiuRuntimeMemoryError):
        resolve_talisman_refinement_names([{'talisman_id': 77, 'name': 54399}], facts)


@pytest.mark.parametrize('name', [True, 0, -1, None])
def test_invalid_name_identity_fails_closed(name):
    with pytest.raises(FanxiuRuntimeMemoryError):
        resolve_talisman_refinement_names([{'talisman_id': 77, 'name': name}], localization())


def test_literal_runtime_name_does_not_require_a_numeric_lookup():
    result = resolve_talisman_refinement_names(
        [{'talisman_id': 77, 'name': '璃水珠'}], localization({}))
    assert result[0]['name'] == '璃水珠'
    assert result[0]['name_source'] == 'runtime_string'

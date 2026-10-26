"""Stable count text and safety-budget contracts, without a simulated game."""
import json
from pathlib import Path

import pytest

from backend.core.fanxiu.data_annotation.tasks.xianyuan_duel import parse_xianyuan_duel_remaining


def test_real_crop_is_accepted_but_contaminated_whole_frame_is_not_corrected():
    r = json.loads((Path(__file__).parent / 'fixtures/fanxiu_xianyuan_remaining_plus.json').read_text(encoding='utf-8'))
    assert parse_xianyuan_duel_remaining(r['count_crop_text']) == r['native_remaining_challenges']
    with pytest.raises(ValueError):
        parse_xianyuan_duel_remaining(r['whole_frame_text'])


@pytest.mark.parametrize('count', range(8))
def test_single_cycle_values_include_zero_and_the_safety_limit(count):
    assert parse_xianyuan_duel_remaining(f'剩余挑战次数： {count}') == count


@pytest.mark.parametrize('text', ['41', '次数：44', '剩余挑战次数：8', '次数：41+', '次数：99'])
def test_no_multi_digit_guess_can_expand_the_budget(text):
    with pytest.raises(ValueError):
        parse_xianyuan_duel_remaining(text)


@pytest.mark.parametrize('text', ['', '次数：', '4/7', '剩余挑战次数：4 另有1', '次数：-1', '次数：4.1', '4+1', '次数：01', '次数：04'])
def test_missing_or_ambiguous_text_grants_no_count(text):
    assert parse_xianyuan_duel_remaining(text) is None


def test_explicit_lower_budget_is_retained():
    with pytest.raises(ValueError):
        parse_xianyuan_duel_remaining('次数：4', maximum=3)
    assert parse_xianyuan_duel_remaining('次数：4+') == 4

"""Exact empty-field evidence from the real incident b23d #78 frame."""
import pytest

from backend.core.fanxiu.data_annotation.tasks.gift_code import gift_code_field_is_empty


@pytest.mark.parametrize('text', ['点击输入兑换码', ' 点击输入兑换码\n', '点 击 输 入 兑 换 码'])
def test_exact_placeholder_proves_empty(text):
    assert gift_code_field_is_empty(text)


@pytest.mark.parametrize('text', ['', None, '长空归雁', '点击输入兑换码长空归雁',
                                '请输入正确的兑换码', '点击输入兑换码确定', '点击输入兑換码'])
def test_missing_mixed_or_approximate_text_cannot_skip_clearing(text):
    assert not gift_code_field_is_empty(text)

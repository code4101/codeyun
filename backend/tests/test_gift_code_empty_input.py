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


from backend.core.fanxiu.data_annotation.tasks.gift_code import gift_code_receipt_confirmed


def test_exact_role_and_code_native_receipt_can_skip_submission():
    receipt = {'confirmed': True, 'role_id': 'role1', 'code': '长空归雁',
               'result': {'proof': 'native_success_close'}}
    assert gift_code_receipt_confirmed(receipt, 'role1', '长空归雁')
    assert not gift_code_receipt_confirmed(receipt, 'role2', '长空归雁')
    assert not gift_code_receipt_confirmed(receipt, 'role1', '暮秋怀远')


@pytest.mark.parametrize('proof', ['transport_success', 'submitted', '', None])
def test_transport_or_submission_is_not_a_receipt(proof):
    assert not gift_code_receipt_confirmed(
        {'confirmed': True, 'role_id': 'role1', 'code': '长空归雁', 'result': {'proof': proof}},
        'role1', '长空归雁')


@pytest.mark.parametrize('receipt', [None, {}, {'confirmed': True}, {'result': 'reward'}])
def test_incomplete_receipt_does_not_skip_submission(receipt):
    assert not gift_code_receipt_confirmed(receipt, 'role1', '长空归雁')

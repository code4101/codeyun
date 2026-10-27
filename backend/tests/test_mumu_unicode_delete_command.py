"""Pure delete-command whitelist/order contract; real effects require MuMu."""
import pytest

from backend.core.fanxiu.client.mumu_control import unicode_delete_shell_command


def test_delete_sequence_preserves_order_and_budget_without_multi_key_argv():
    keys = ['KEYCODE_MOVE_END', *['KEYCODE_DEL'] * 40]
    commands = unicode_delete_shell_command(keys).split('; ')
    assert commands == ['input keyevent KEYCODE_MOVE_END', *['input keyevent KEYCODE_DEL'] * 40]


@pytest.mark.parametrize('keys', [[], ['KEYCODE_MOVE_END'], ['KEYCODE_CLEAR'],
                                 ['KEYCODE_DEL', 'KEYCODE_ENTER'],
                                 ['KEYCODE_DEL', 'KEYCODE_BACK'],
                                 ['KEYCODE_DEL', 'KEYCODE_A'],
                                 ['KEYCODE_DEL; input tap 1 1']])
def test_non_delete_or_untrusted_keys_never_enter_delete_route(keys):
    assert unicode_delete_shell_command(keys) is None

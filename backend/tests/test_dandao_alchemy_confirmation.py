"""The timing alert whitelist is a spending authorization boundary."""
import pytest

from backend.core.fanxiu.data_annotation.tasks.dandao_resource_use import alchemy_confirmation_seconds


def test_native_timing_warning_accepts_ocr_spacing_and_colons():
    assert alchemy_confirmation_seconds(
        '“丹道问鼎”即将结束，炼丹炉被仙法限制，炼制丹药将变为 '
        '21:00-21：30之间6秒100颗 21:30-22:00之间6秒1颗 '
        '炼制当前选择丹药需要：00:00:54') == 54


@pytest.mark.parametrize('text', [
    '提示 确认',
    '丹道问鼎已结束，是否继续炼制？',
    '丹道问鼎即将结束，炼丹炉被仙法限制，炼制当前选择丹药需要：00:99:54',
    '丹道问鼎即将结束，炼丹炉被仙法限制，炼制当前选择丹药需要：54',
])
def test_unverified_alert_never_authorizes_confirmation(text):
    with pytest.raises(RuntimeError):
        alchemy_confirmation_seconds(text)

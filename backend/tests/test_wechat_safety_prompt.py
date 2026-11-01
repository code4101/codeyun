"""_check_safe only trusts real prompt carriers, never chat text (d13: a bubble saying 重新登录)."""
import numpy as np
import pytest

from backend.core.messaging.wechat_vision import actions
from backend.core.messaging.wechat_vision.context import SceneNotFound, WeChatContext
from backend.core.messaging.wechat_vision.window import WindowFrame


class Ctx(WeChatContext):
    """Real assets and image matching; OCR lines are given per window."""

    def __init__(self, frames, lines):
        super().__init__(windows=None)
        self.frames, self.lines = frames, lines

    def ocr(self, frame, box=None, *, pad=4):
        return self.lines.get(frame.hwnd, [])


def line(text, x, y, w=200, h=20):
    return {'text': text, 'x': x, 'y': y, 'w': w, 'h': h}


def frame(hwnd, image, *, main=False):
    return WindowFrame(hwnd=hwnd, cls='Qt51514QWindowIcon', title='', main=main,
                       client=(0, 0, image.shape[1], image.shape[0]), image=image)


@pytest.fixture(scope='module')
def main_image():
    ctx = WeChatContext(windows=None)
    return ctx._reference(ctx.view('主窗口'))


def check(frames, lines):
    return actions.safety_prompt(Ctx(frames, lines))


def test_chat_text_saying_relogin_does_not_stop(main_image):
    w, h = main_image.shape[1], main_image.shape[0]
    lines = {1: [line('代号4101', w // 2, 20), line('提示：token 过期，请重新登录后再试', int(w * 0.55), h // 2, 320),
                 line('确定', int(w * 0.9), h // 2 + 60, 40),  # own bubble right-aligned
                 line('安全生产群', 80, 200, 120), line('下线通知已发', 80, 260, 120)]}
    assert check([frame(1, main_image, main=True)], lines) is None
    actions._check_safe(Ctx([frame(1, main_image, main=True)], lines))  # does not raise


def test_centred_mask_dialog_in_main_window_stops(main_image):
    w, h = main_image.shape[1], main_image.shape[0]
    lines = {1: [line('当前账号存在安全风险', w // 2 - 100, h // 2 - 40), line('确定', w // 2 - 20, h // 2 + 40, 40)]}
    assert check([frame(1, main_image, main=True)], lines) == '当前账号存在安全风险'


def test_login_page_without_nav_stops(main_image):
    blank = np.full_like(main_image, 245)
    assert check([frame(1, blank, main=True)], {1: [line('扫码登录', 100, 300), line('仅传输文件', 100, 340)]}) == '扫码登录'
    assert check([frame(1, blank, main=True)], {1: [line('你已退出微信，请重新登录', 100, 300)]}) == '你已退出微信，请重新登录'
    with pytest.raises(SceneNotFound, match='已停止'):
        actions._check_safe(Ctx([frame(1, blank, main=True)], {1: [line('进入微信', 100, 300)]}))


def test_offline_dialog_window_stops(main_image):
    dialog = np.full((180, 360, 3), 250, np.uint8)
    lines = {1: [line('提示：token 过期，请重新登录', 400, 300, 320)], 2: [line('你的账号已在其他设备登录，当前设备已下线', 20, 60)]}
    assert check([frame(1, main_image, main=True), frame(2, dialog)], lines) == '你的账号已在其他设备登录，当前设备已下线'


def test_nav_bar_is_found_on_the_real_main_window(main_image):
    ctx = Ctx([], {})
    assert actions._has_nav(ctx, frame(1, main_image, main=True))
    assert not actions._has_nav(ctx, frame(1, np.full_like(main_image, 245), main=True))

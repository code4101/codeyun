"""_check_safe only trusts real prompt carriers, never chat text (d13: a bubble saying 重新登录)."""
import numpy as np
import pytest

from backend.core.messaging.wechat_vision import actions
from backend.core.messaging.wechat_vision import assets
from backend.core.messaging.wechat_vision.context import SceneNotFound, WeChatContext
from backend.core.messaging.wechat_vision.window import WindowFrame


class Ctx(WeChatContext):
    """Isolated annotated scenes and real pixel matching; OCR is given per window."""
    scene_tree = None
    scene_root = None

    def __init__(self, frames, lines):
        super().__init__(windows=None, tree=self.scene_tree, root=self.scene_root)
        self.frames, self.lines = frames, lines

    def ocr(self, frame, box=None, *, pad=4):
        return self.lines.get(frame.hwnd, [])


def line(text, x, y, w=200, h=20):
    return {'text': text, 'x': x, 'y': y, 'w': w, 'h': h}


def frame(hwnd, image, *, main=False):
    return WindowFrame(hwnd=hwnd, cls='Qt51514QWindowIcon', title='', main=main,
                       client=(0, 0, image.shape[1], image.shape[0]), image=image)


@pytest.fixture(scope='module', autouse=True)
def main_image(tmp_path_factory):
    # Unit tests must not depend on a developer's live annotation directory or
    # its current data-dir setting. Still exercise the real image matcher.
    root = tmp_path_factory.mktemp('wechat-safety-scenes')
    image = np.full((1151, 958, 3), 245, np.uint8)
    boxes = [(15, 100, 20, 20), (300, 50, 20, 20)]
    for x, y, w, h in boxes:
        image[y:y+h, x:x+w] = 20
    tree = []
    filename = assets.store_image(image, 1, root)
    shapes = [assets.make_shape(name, box, (958, 1151)) for name, box in zip(actions.NAV_SHAPES, boxes)]
    assets.upsert_view(tree, title='主窗口', filename=filename, size=(958, 1151), window='main', shapes=shapes)
    popup = np.zeros((40, 40, 3), np.uint8)
    for index, title in enumerate(actions.CONTENT_POPUPS, 2):
        filename = assets.store_image(popup, index, root)
        assets.upsert_view(tree, title=title, filename=filename, size=(40, 40), window='popup',
            shapes=[assets.make_shape('弹窗标识', (5, 5, 20, 20), (40, 40), identity='required')])
    Ctx.scene_tree, Ctx.scene_root = tree, root
    yield image
    Ctx.scene_tree, Ctx.scene_root = None, None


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


def test_nav_bar_is_found_using_annotated_pixels(main_image):
    ctx = Ctx([], {})
    assert actions._has_nav(ctx, frame(1, main_image, main=True))
    assert not actions._has_nav(ctx, frame(1, np.full_like(main_image, 245), main=True))

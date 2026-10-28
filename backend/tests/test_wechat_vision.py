"""WeChat vision executor on synthetic frames: no desktop, no WeChat, no OCR service."""
import cv2
import numpy as np
import pytest

from backend.core.messaging.wechat_vision import assets
from backend.core.messaging.wechat_vision import context as context_module
from backend.core.messaging.wechat_vision.context import SceneNotFound, WeChatContext
from backend.core.messaging.wechat_vision.match import foreground_mask, locate, pixel_similarity, scan, text_matches
from backend.core.messaging.wechat_vision.window import WindowFrame

SIZE = (200, 160)


def canvas(color=(240, 240, 240), size=SIZE):
    return np.full((size[1], size[0], 3), color, dtype=np.uint8)


def icon(image, x, y, color=(60, 60, 60)):
    cv2.rectangle(image, (x, y), (x + 11, y + 11), color, 2)
    cv2.line(image, (x, y), (x + 11, y + 11), color, 1)
    return image


def frame(image, *, main=True, cls='Qt51514QWindowIcon', hwnd=None):
    return WindowFrame(hwnd=hwnd or (1 if main else 2), cls=cls, title='微信' if main else 'Weixin', main=main,
                       client=(0, 0, image.shape[1], image.shape[0]), image=image)


class FakeWindows:
    def __init__(self, *frames):
        self.frames = list(frames)
        self.clicks = []

    def capture(self):
        return list(self.frames)

    def click(self, hwnd, x, y, *, double=False):
        self.clicks.append((hwnd, round(x), round(y)))


@pytest.fixture
def root(tmp_path):
    return tmp_path


def register(root, image, title, shapes, *, window='main', window_class='', layer=None):
    tree = assets.load_tree(root)
    filename = assets.store_image(image, assets.next_number(tree, root), root)
    size = (image.shape[1], image.shape[0])
    built = [assets.make_shape(spec.pop('title'), spec.pop('box'), size, **spec) for spec in shapes]
    assets.upsert_view(tree, title=title, filename=filename, size=size, window=window, shapes=built,
                       layer=layer, window_class=window_class)
    assets.save_tree(tree, root)
    return filename


def test_pixel_rules_follow_fanxiu_semantics():
    reference = icon(canvas(), 20, 20)
    assert pixel_similarity(reference, reference.copy()) == 100
    shifted = icon(canvas(), 23, 21)
    box = (18, 18, 16, 16)
    template = reference[18:34, 18:34]
    assert locate(template, shifted, box).similarity < 90
    moved = locate(template, shifted, box, radius=4)
    assert moved.similarity == 100 and moved.box[:2] == (21, 19)
    many = icon(icon(icon(canvas(), 20, 20), 80, 20), 140, 100)
    hits = scan(template, many)
    assert sorted(hit.box[:2] for hit in hits) == [(18, 18), (78, 18), (138, 98)]


def test_foreground_mask_ignores_translucent_backdrop():
    reference = icon(canvas((220, 220, 225)), 4, 4)[0:20, 0:20]
    tinted = icon(canvas((180, 205, 235)), 4, 4)[0:20, 0:20]  # backdrop follows the wallpaper
    assert pixel_similarity(reference, tinted) < 50
    assert pixel_similarity(reference, tinted, mask=foreground_mask(reference)) == 100
    assert pixel_similarity(reference, canvas((180, 205, 235))[0:20, 0:20], mask=foreground_mask(reference)) < 10


@pytest.mark.parametrize('actual,target,mode,expected', [
    ('文件传输助手', '文件传输助手', 'exact', True), ('文件传输助手打开', '文件传输助手', 'exact', False),
    ('…发到「文件传输助手」', '文件传输助手', 'contains', True), ('共 2 条', '共2条', 'exact', True),
    ('0001.png', '*.png', 'wildcard', True), ('考勤工作(2)', r'考勤工作\(\d+\)', 'regex', True),
])
def test_text_matching(actual, target, mode, expected):
    assert text_matches(actual, target, mode) is expected


def test_assets_round_trip_and_removal(root):
    image = icon(canvas(), 20, 20)
    register(root, image, '主窗口', [{'title': '图标', 'box': (18, 18, 16, 16), 'identity': 'required'}], layer=1)
    with pytest.raises(ValueError):
        assets.upsert_view(assets.load_tree(root), title='主窗口', filename='0099.png', size=SIZE, window='main', shapes=[])
    register(root, image, '其他', [{'title': '图标', 'box': (18, 18, 16, 16), 'identity': 'required'}])
    tree = assets.load_tree(root)
    assert [node['filename'] for node in assets.iter_images(tree)] == ['0001.png', '0002.png']
    assert assets.remove_view(tree, '其他', root) == '0002.png'
    assert not assets.image_path('0002.png', root).exists()
    with pytest.raises(ValueError):
        assets.image_path('../x.png', root)


def test_scenes_anchor_window_class_and_navigation(root):
    main = icon(icon(canvas(), 10, 10), 10, SIZE[1] - 22)
    register(root, main, '主窗口', [
        {'title': '顶部图标', 'box': (8, 8, 16, 16), 'identity': 'required'},
        {'title': '底部图标', 'box': (8, SIZE[1] - 24, 16, 16), 'identity': 'required', 'anchor': 'bottom'},
        {'title': '入口', 'box': (60, 10, 40, 20), 'image': 'off', 'jump': '面板'},
    ], layer=1)
    panel = icon(canvas((250, 250, 250), (120, 80)), 100, 4)
    register(root, panel, '面板', [
        {'title': '关闭', 'box': (98, 2, 16, 16), 'identity': 'required', 'anchor': 'right'},
    ], window='popup', window_class='ToolSaveBits')

    taller = icon(icon(canvas(size=(200, 200)), 10, 10), 10, 178)  # bottom anchor follows the window edge
    wider_panel = icon(canvas((250, 250, 250), (150, 90)), 130, 4)  # right anchor follows the popup edge
    windows = FakeWindows(frame(taller), frame(wider_panel, main=False, cls='Qt51514QWindowToolSaveBits'))
    ctx = WeChatContext(windows, root=root)
    assert [view.title for view, _ in ctx.scenes(update=True)] == ['主窗口', '面板']
    ctx.click('面板', '关闭')
    assert windows.clicks[-1] == (2, 136, 10)

    windows.frames[1] = frame(wider_panel, main=False, cls='Qt51514QWindowIcon')
    assert [view.title for view, _ in ctx.scenes(update=True)] == ['主窗口']

    # Navigation clicks the 入口 edge of 主窗口; the click opens the panel popup.
    windows.frames = [frame(taller)]

    def click_opens_panel(hwnd, x, y, *, double=False):
        windows.clicks.append((hwnd, round(x), round(y)))
        windows.frames.append(frame(wider_panel, main=False, cls='Qt51514QWindowToolSaveBits'))
    windows.click = click_opens_panel
    assert ctx.go_scene('面板').title == '面板'
    assert windows.clicks[-1] == (1, 80, 20)


def test_missing_scene_reports_last_frames(root, monkeypatch):
    register(root, icon(canvas(), 10, 10), '主窗口', [{'title': '图标', 'box': (8, 8, 16, 16), 'identity': 'required'}])
    monkeypatch.setattr(context_module, 'POLL_SECONDS', 0)
    ctx = WeChatContext(FakeWindows(frame(canvas())), root=root)
    with pytest.raises(SceneNotFound) as error:
        ctx.wait_for('主窗口', timeout=0)
    assert error.value.frames and error.value.frames[0].main
    with pytest.raises(SceneNotFound):
        ctx.click('主窗口', '图标')  # never clicks an unverified location


def test_ocr_identity_runs_only_on_matching_windows(root, monkeypatch):
    calls = []
    monkeypatch.setattr(context_module, 'ocr_lines', lambda image, origin: calls.append(image.shape) or
                        [{'text': '搜索网络结果', 'x': origin[0], 'y': origin[1], 'w': 50, 'h': 10}])
    register(root, icon(canvas(), 10, 10), '主窗口', [{'title': '图标', 'box': (8, 8, 16, 16), 'identity': 'required'}])
    register(root, canvas((250, 250, 250), (120, 80)), '搜索结果', [
        {'title': '标题', 'box': (0, 0, 120, 20), 'identity': 'decisive', 'ocr_text': '搜索网络结果'}],
        window='popup', window_class='ToolSaveBits')
    viewer = frame(canvas(size=(120, 80)), main=False, cls='Qt51514QWindowIcon', hwnd=3)
    ctx = WeChatContext(FakeWindows(frame(icon(canvas(), 10, 10)), viewer), root=root)
    assert [view.title for view, _ in ctx.scenes(update=True)] == ['主窗口']
    assert calls == []
    ctx.windows.frames.append(frame(canvas((250, 250, 250), (120, 80)), main=False, cls='Qt51514QWindowToolSaveBits'))
    assert [view.title for view, _ in ctx.scenes(update=True)] == ['主窗口', '搜索结果']
    assert len(calls) == 1

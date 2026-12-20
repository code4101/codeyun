"""WeChat vision executor on synthetic frames: no desktop, no WeChat, no OCR service."""
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from backend.core.messaging.wechat_vision import assets
from backend.core.messaging.wechat_vision import context as context_module
from backend.core.messaging.wechat_vision.context import SceneNotFound, WeChatContext
from backend.core.messaging.wechat_vision.match import foreground_mask, locate, pixel_similarity, scan, text_matches
from backend.core.messaging.wechat_vision.window import WindowFrame


def test_search_box_placeholder_tolerates_ocr_decoration():
    from backend.core.messaging.wechat_vision import actions
    for text in ('搜索', 'Q搜索', 'Q 搜索', 'Q.搜索', 'Q·搜索', '🔍搜索'):
        assert actions.search_box_label(text) == '搜索'
    assert actions.search_box_label('搜索群') == '搜索群'
    box = actions.search_box_by_text([{'text': 'Q.搜索', 'x': 1, 'y': 2, 'w': 3, 'h': 4}])
    assert box == (1, 2, 3, 4)


@pytest.fixture(autouse=True)
def desktop_lease(tmp_path, monkeypatch):
    """Window inputs require the desktop lease (night15); hold one in a private store."""
    from backend.core.runtime import resource_leases as rl
    monkeypatch.delenv(rl.SESSION_TOKEN_ENV, raising=False)
    with rl.hold_resource(rl.DESKTOP_GUI_RESOURCE, 'test', store=rl.ResourceLeaseStore(tmp_path / 'leases')) as lease:
        yield lease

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
    from backend.core.messaging.wechat_vision.window import STANDARD_LAYOUT
    assets.set_tree_layout(tree, STANDARD_LAYOUT)  # stored trees must carry the standard layout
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


def test_non_96_dpi_resampled_capture_keeps_icon_identity(root):
    """125% display rendering + logical_image normalization must not lose thin icon matches."""
    reference = icon(canvas(), 20, 20)
    register(root, reference, '面板', [
        {'title': '图标', 'box': (18, 18, 16, 16), 'identity': 'required'},
    ])
    upscaled = cv2.resize(reference, (250, 200), interpolation=cv2.INTER_LINEAR)
    downscaled = cv2.resize(upscaled, (200, 160), interpolation=cv2.INTER_AREA)
    assert pixel_similarity(reference[18:34, 18:34], downscaled[18:34, 18:34]) < 90

    def frame_at(dpi):
        return WindowFrame(hwnd=1, cls='Qt51514QWindowIcon', title='微信', main=True,
                           client=(0, 0, 200, 160), image=downscaled, dpi=dpi)

    assert WeChatContext(FakeWindows(frame_at(96)), root=root).is_visible('面板') is None
    assert WeChatContext(FakeWindows(frame_at(120)), root=root).is_visible('面板') is not None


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


def panes(divider, nav=58, size=(944, 1032)):
    """Synthetic main window: nav | session list | chat, with list rows crossing the list."""
    image = canvas((250, 250, 250), size)
    image[:, :nav + 1] = (192, 187, 187)
    image[:, nav + 1:divider + 1] = (240, 238, 238)
    for y in range(80, size[1], 65):
        cv2.putText(image, 'row', (nav + 20, y), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (40, 40, 40), 1)
    cv2.putText(image, 'bubble', (divider + 30, size[1] // 2), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (30, 30, 30), 2)
    return image


def test_pane_divider_finds_list_chat_boundary_not_text():
    from backend.core.messaging.wechat_vision.match import pane_divider, vertical_edges
    from backend.core.messaging.wechat_vision.window import DIVIDER_SEARCH, STANDARD_LAYOUT
    image = panes(STANDARD_LAYOUT['divider_x'])
    assert pane_divider(image, DIVIDER_SEARCH) == STANDARD_LAYOUT['divider_x']
    assert vertical_edges(image, (0, 120)) == [STANDARD_LAYOUT['nav_edge_x']]
    assert pane_divider(panes(402), DIVIDER_SEARCH) == 402
    assert pane_divider(canvas((250, 250, 250), (944, 1032)), DIVIDER_SEARCH) is None


def test_divider_offset_tolerance():
    from backend.core.messaging.wechat_vision.window import divider_offset
    assert not divider_offset(335, 335) and not divider_offset(337, 335) and not divider_offset(333, 335)
    assert divider_offset(338, 335) and divider_offset(320, 335)


def test_outer_rect_compensates_invisible_borders():
    from backend.core.messaging.wechat_vision.window import outer_for_visible, rect_within
    outer, visible = (953, 0, 1927, 1159), (960, 0, 1920, 1152)  # live WeChat 4.x borders
    target = (960, 0, 1906, 1033)
    assert outer_for_visible(outer, visible, target) == (953, 0, 960, 1040)
    assert rect_within((961, 0, 1906, 1034), target) and not rect_within((962, 0, 1906, 1033), target)


class FakeLayoutWindows:
    """WeChatWindows.align_layout against scripted layout readings and recorded drags."""

    def __init__(self, readings):
        from backend.core.messaging.wechat_vision.window import WeChatWindows
        self.readings, self.drags, self.main_hwnd = list(readings), [], 1
        self.align = WeChatWindows.align_layout.__get__(self)
        self._align_keys = WeChatWindows._align_keys.__get__(self)

    def measure_layout(self):
        return self.readings.pop(0)

    def drag(self, hwnd, x, y, to_x, *, to_y=None):
        self.drags.append((x, y, to_x, to_y))


def L(divider=335, input_top=796, nav=58):
    return {'nav_edge_x': nav, 'divider_x': divider, 'input_top_y': input_top}


def test_align_layout_corrects_short_drags_by_residual(monkeypatch):
    monkeypatch.setattr('time.sleep', lambda _: None)
    # divider 402 -> lands 333 (2px short) -> second drop adds the residual -> 335;
    # input edge 900 -> lands 799 -> second drop -> 796.
    windows = FakeLayoutWindows([L(402, 900), L(333, 900), L(335, 900), L(335, 900),
                                 L(335, 799), L(335, 796), L(335, 796)])
    result = windows.align(chat_open=True)
    assert result['after'] == L() and result['drags'] == {'divider_x': 2, 'input_top_y': 2}
    assert windows.drags[0][0] == 403 and windows.drags[0][2] == 336  # grab/drop one pixel past the edge
    assert windows.drags[1][2] - windows.drags[0][2] == 2
    assert windows.drags[2][1] == 901 and windows.drags[3][3] - windows.drags[2][3] == -3


def test_align_layout_without_open_chat_ignores_missing_input_edge(monkeypatch):
    monkeypatch.setattr('time.sleep', lambda _: None)
    windows = FakeLayoutWindows([L(333, None), L(333, None)])
    result = windows.align(chat_open=lambda: False)
    assert result['drags'] == {'divider_x': 0} and result['chat_open'] is False and not windows.drags
    with pytest.raises(RuntimeError, match='input_top_y'):
        FakeLayoutWindows([L(335, None), L(335, None)]).align(chat_open=True)


def test_align_layout_accepts_small_initial_drift_without_dragging(monkeypatch):
    monkeypatch.setattr('time.sleep', lambda _: None)
    windows = FakeLayoutWindows([L(333, 797), L(333, 797), L(333, 797)])
    assert windows.align(chat_open=True)['drags'] == {'divider_x': 0, 'input_top_y': 0} and not windows.drags


def test_align_layout_fails_closed(monkeypatch):
    monkeypatch.setattr('time.sleep', lambda _: None)
    with pytest.raises(RuntimeError, match='未能对齐'):
        FakeLayoutWindows([L(402)] * 5).align()
    with pytest.raises(RuntimeError, match='未检测到'):
        FakeLayoutWindows([L(None)]).align()
    with pytest.raises(RuntimeError, match='导航栏'):
        FakeLayoutWindows([L(nav=72)]).align()


def test_context_rejects_assets_from_another_layout(tmp_path):
    from backend.core.messaging.wechat_vision.context import check_layout
    from backend.core.messaging.wechat_vision.window import STANDARD_LAYOUT
    tree = [{'type': 'folder', 'title': '场景', 'children': []}]
    check_layout(tree, required=False)  # synthetic trees may omit the layout
    with pytest.raises(RuntimeError, match='重采'):
        check_layout(tree)
    assets.set_tree_layout(tree, {**STANDARD_LAYOUT, 'divider_x': 340})
    with pytest.raises(RuntimeError, match='重采'):
        WeChatContext(FakeWindows(), tree)
    assets.set_tree_layout(tree, STANDARD_LAYOUT)
    assets.save_tree(tree, tmp_path)
    WeChatContext(FakeWindows(), root=tmp_path)  # stored and code layouts agree


def test_layout_drift_thresholds():
    from backend.core.messaging.wechat_vision.window import layout_drift
    assert not layout_drift(333, 335) and layout_drift(332, 335)
    assert not layout_drift(334, 335, dragged=True) and layout_drift(333, 335, dragged=True)


def test_measure_layout_finds_all_three_boundaries():
    from backend.core.messaging.wechat_vision.window import STANDARD_LAYOUT, measure_layout
    image = panes(STANDARD_LAYOUT['divider_x'], size=STANDARD_LAYOUT['client_size'])
    image[STANDARD_LAYOUT['input_top_y'] + 1:, STANDARD_LAYOUT['divider_x'] + 1:] = (245, 245, 245)
    assert measure_layout(image) == {k: STANDARD_LAYOUT[k] for k in ('nav_edge_x', 'divider_x', 'input_top_y')}
    image[600:603, 500:800] = (30, 30, 30)  # a bubble line that does not span the chat width
    assert measure_layout(image)['input_top_y'] == STANDARD_LAYOUT['input_top_y']


def test_horizontal_edges_need_full_width():
    from backend.core.messaging.wechat_vision.match import horizontal_edges, pane_boundary
    image = canvas((250, 250, 250), (300, 300))
    image[200:] = (240, 240, 240)
    image[100:102, 0:100] = (0, 0, 0)
    assert horizontal_edges(image, (0, 299), (0, 300)) == [199]
    assert pane_boundary(canvas((250, 250, 250), (300, 300)), (0, 299), (0, 300)) is None


def test_layout_metadata_roundtrip(tmp_path):
    from backend.core.messaging.wechat_vision.window import STANDARD_LAYOUT
    tree = [{'type': 'folder', 'title': '场景', 'children': []}]
    assert assets.tree_layout(tree) is None
    assets.set_tree_layout(tree, STANDARD_LAYOUT)
    assets.save_tree(tree, tmp_path)
    loaded = assets.tree_layout(assets.load_tree(tmp_path))
    assert loaded['divider_x'] == 335 and loaded['visible_size'] == [960, 1152]
    empty = []
    assets.set_tree_layout(empty, {'divider_x': 1})
    assert empty[0]['title'] == '场景' and assets.tree_layout(empty) == {'divider_x': 1}


def test_standard_rect_is_right_half():
    from backend.core.messaging.wechat_vision.window import standard_rect
    assert standard_rect((0, 0, 1920, 1152)) == (960, 0, 1920, 1152)



def test_short_work_area_preserves_message_and_draft_boundaries(root):
    from backend.core.messaging.wechat_vision.window import STANDARD_LAYOUT, layout_for_client, measure_layout

    height = 1032  # 1080p with a 48px taskbar; client height was verified on the account.
    client_size = (958, height)
    target = layout_for_client(client_size, (960, height))
    assert target['input_top_y'] == 677
    image = panes(target['divider_x'], size=client_size)
    image[678:, 336:] = (245, 245, 245)
    assert measure_layout(image)['input_top_y'] == 677

    reference = canvas(size=STANDARD_LAYOUT['client_size'])
    register(root, reference, '聊天面板', [
        {'title': '消息区', 'box': (337, 122, 621, 669)},
        {'title': '输入框', 'box': (345, 879, 599, 200), 'anchor': 'bottom'},
    ])
    ctx = WeChatContext(FakeWindows(frame(image)), root=root)
    _, top, _, rows = ctx._shape_box(ctx.shape('聊天面板', '消息区'), client_size)
    assert top == 122 and top + rows == 672
    _, input_top, _, input_h = ctx._shape_box(ctx.shape('聊天面板', '输入框'), client_size)
    assert input_top > 677 and input_top + input_h < height


def test_large_work_area_expands_transcript_to_full_window(root):
    from backend.core.messaging.wechat_vision.window import STANDARD_LAYOUT, standard_rect
    assert standard_rect((0, 0, 2048, 1488)) == (1024, 0, 2048, 1488)
    assert standard_rect((-1366, 0, 0, 720), dpi=120) == (-852, 0, 0, 720)
    register(root, canvas(size=STANDARD_LAYOUT['client_size']), '聊天面板', [
        {'title': '消息区', 'box': (337, 122, 621, 669)},
    ])
    ctx = WeChatContext(FakeWindows(), root=root)
    assert ctx._shape_box(ctx.shape('聊天面板', '消息区'), (1022, 1487)) == (337, 122, 685, 1005)


def test_scaled_click_lifts_only_the_owned_window_and_rechecks_the_hit(monkeypatch):
    import win32con
    import win32gui
    import win32process
    from backend.core.devices import window_capture_preview, window_projection
    from backend.core.messaging.wechat_vision import window

    windows = window.WeChatWindows('a', 7, 101)
    monkeypatch.setattr(window, 'window_dpi', lambda hwnd: 120)
    monkeypatch.setattr(win32gui, 'GetClassName', lambda hwnd: 'QWindowIcon')
    monkeypatch.setattr(win32gui, 'IsWindow', lambda hwnd: True)
    monkeypatch.setattr(win32gui, 'GetWindowLong', lambda hwnd, _: win32con.WS_EX_TOPMOST if hwnd == 202 else 0)
    monkeypatch.setattr(win32process, 'GetWindowThreadProcessId', lambda hwnd: (1, 7 if hwnd == 101 else 8))
    monkeypatch.setattr(window_capture_preview, 'get_capture_rect', lambda *_: (100, 200, 1350, 1200))
    positions, lifted, focused = [], [], []
    hits = iter([202, 202, 101])
    monkeypatch.setattr(window_projection, '_set_cursor', positions.append)
    monkeypatch.setattr(window_projection, '_cursor_pos', lambda: positions[-1])
    monkeypatch.setattr(window_projection, '_root_window_at', lambda point: next(hits))
    monkeypatch.setattr(windows, '_focus', focused.append)
    monkeypatch.setattr(windows, '_set_topmost', lambda hwnd, *, enabled: lifted.append((hwnd, enabled)))

    assert windows._point(101, 400, 200) == (600, 450)
    assert focused == [101] and lifted == [(101, True)]
    assert windows._promoted_windows == [101]
    assert window.logical_image(canvas(size=(1250, 1000)), 120).shape[:2] == (800, 1000)


def test_display_change_aborts_before_input(monkeypatch):
    from backend.core.messaging.wechat_vision import alignment, window
    windows = window.WeChatWindows('a', 7, 101)
    windows._display_profile = {'work_area': [0, 0, 1920, 1032], 'dpi': 96}
    monkeypatch.setattr(alignment, 'display_profile',
                        lambda hwnd: {'work_area': [0, 0, 2048, 1488], 'dpi': 96})
    with pytest.raises(RuntimeError, match='工作区或缩放已变化'):
        windows.click(101, 400, 200)


def test_capture_discards_frame_taken_during_resize(monkeypatch):
    import win32gui
    from backend.core.devices import window_capture_preview
    from backend.core.messaging.wechat_vision import window

    windows = window.WeChatWindows('a', 7, 101)
    monkeypatch.setattr(windows, '_require_owned', lambda hwnd: None)
    monkeypatch.setattr(window, 'process_windows', lambda pid: [101])
    monkeypatch.setattr(window, 'window_dpi', lambda hwnd: 96)
    monkeypatch.setattr(win32gui, 'IsIconic', lambda hwnd: False)
    monkeypatch.setattr(win32gui, 'GetClassName', lambda hwnd: 'QWindowIcon')
    monkeypatch.setattr(win32gui, 'GetWindowText', lambda hwnd: '微信')
    monkeypatch.setattr(window.time, 'sleep', lambda seconds: None)
    sizes = iter([(760, 560), (820, 640)])
    images = iter([canvas(size=(760, 560)), canvas(size=(820, 640))])
    monkeypatch.setattr(window, 'client_extent', lambda hwnd: next(sizes))
    monkeypatch.setattr(window_capture_preview, 'get_capture_rect', lambda *_: (100, 200, 920, 840))
    monkeypatch.setattr(window_capture_preview, 'capture_by_printwindow', lambda *_: next(images))
    monkeypatch.setattr(window_capture_preview, 'looks_blank', lambda image: False)
    captured, = windows.capture()
    assert captured.size == (820, 640)


def test_popup_resize_rejects_old_point_but_moving_same_size_window_remaps_it(monkeypatch):
    import win32gui
    from backend.core.devices import window_capture_preview, window_projection
    from backend.core.messaging.wechat_vision import window

    windows = window.WeChatWindows('a', 7, 101)
    hwnd = 202
    windows._captured_geometry[hwnd] = (600, 500, 96)
    rect = [400, 300, 1000, 800]
    positions = []
    monkeypatch.setattr(window, 'window_dpi', lambda hwnd: 96)
    monkeypatch.setattr(win32gui, 'GetClassName', lambda hwnd: 'QWindowIcon')
    monkeypatch.setattr(window_capture_preview, 'get_capture_rect', lambda *_: tuple(rect))
    monkeypatch.setattr(window_projection, '_set_cursor', positions.append)
    monkeypatch.setattr(window_projection, '_cursor_pos', lambda: positions[-1])
    monkeypatch.setattr(window_projection, '_root_window_at', lambda point: hwnd)
    assert windows._point(hwnd, 100, 50) == (500, 350)
    rect[2] += 100
    with pytest.raises(window.WindowGeometryChanged, match='未点击'):
        windows._point(hwnd, 100, 50)
    assert positions == [(500, 350)]


def test_main_resize_is_rejected_without_a_monitor_change(monkeypatch):
    from backend.core.messaging.wechat_vision import window
    windows = window.WeChatWindows('a', 7, 101)
    windows._aligned_client_size = (1022, 1487)
    monkeypatch.setattr(window, 'client_extent', lambda hwnd: (910, 1050))
    with pytest.raises(window.WindowGeometryChanged, match='主窗口尺寸已变化'):
        windows.click(101, 400, 200)


# -- alignment record: align once per WeChat run, Win32-only fast path ----------

from backend.core.messaging.wechat_vision import alignment

SNAP = {'pid': 27364, 'create_time': 1761700000.123, 'hwnd': 11339020, 'iconic': False,
        'visible': [960, 0, 1920, 1152]}
MEASURED = {'nav_edge_x': 58, 'divider_x': 335, 'input_top_y': 796}


def test_alignment_record_roundtrip(tmp_path):
    assert alignment.load_record('wxid_a', tmp_path) is None
    alignment.save_record('wxid_a', SNAP, MEASURED, root=tmp_path, now=100.0)
    record = alignment.load_record('wxid_a', tmp_path)
    assert record['measured'] == MEASURED and record['aligned_at'] == 100.0
    assert record['layout_hash'] == alignment.layout_hash() and record['visible'] == SNAP['visible']
    alignment.record_path(tmp_path).write_text('{broken', encoding='utf-8')
    assert alignment.load_record('wxid_a', tmp_path) is None  # broken record: one full alignment


@pytest.mark.parametrize('change, reason', [
    ({}, None),
    ({'pid': 1}, 'pid_changed'),
    ({'create_time': 1761799999.0}, 'create_time_changed'),
    ({'hwnd': 7}, 'hwnd_changed'),
    ({'visible': [950, 0, 1910, 1152]}, 'rect_changed'),
    ({'work_area': [0, 0, 1920, 1032]}, 'work_area_changed'),
    ({'dpi': 120}, 'dpi_changed'),
    ({'client_size': [958, 1031]}, 'client_size_changed'),
    ({'iconic': True, 'visible': None}, None),  # minimized is not drift
])
def test_drift_reason(tmp_path, change, reason):
    record = alignment.save_record('wxid_a', SNAP, MEASURED, root=tmp_path)
    assert alignment.drift_reason(record, {**SNAP, **change}) == reason
    assert alignment.drift_reason(None, SNAP) == 'no_record'


def test_drift_reason_on_changed_layout_constant(tmp_path, monkeypatch):
    record = alignment.save_record('wxid_a', SNAP, MEASURED, root=tmp_path)
    from backend.core.messaging.wechat_vision import window
    monkeypatch.setattr(window, 'STANDARD_LAYOUT', {**window.STANDARD_LAYOUT, 'divider_x': 340})
    assert alignment.drift_reason(record, SNAP) == 'layout_changed'


class AlignWindows:
    """WeChatWindows.ensure_aligned with recorded fit/align calls and a fake snapshot."""

    def __init__(self, account_id='wxid_a', pid=27364, hwnd=11339020):
        from backend.core.messaging.wechat_vision.window import WeChatWindows
        self.account_id, self.pid, self.main_hwnd, self.calls = account_id, pid, hwnd, []
        self.ensure_aligned = WeChatWindows.ensure_aligned.__get__(self)

    def _fit(self, size):
        from backend.core.messaging.wechat_vision.window import STANDARD_LAYOUT
        self.calls.append('fit')
        return STANDARD_LAYOUT

    def align_layout(self, layout, chat_open=None):
        self.calls.append('align')
        return {'after': MEASURED, 'drags': {'divider_x': 0}}


@pytest.fixture
def records(tmp_path, monkeypatch):
    snap = dict(SNAP)
    monkeypatch.setattr(alignment, 'snapshot', lambda pid, hwnd: {**snap, 'pid': pid, 'hwnd': hwnd})
    monkeypatch.setattr(alignment, 'record_path', lambda root=None: tmp_path / 'alignment-state.json')
    return snap


def test_ensure_aligned_full_then_fast_then_full_after_move(records):
    windows = AlignWindows()
    assert windows.ensure_aligned()['path'] == 'full' and windows.calls == ['fit', 'align']
    assert windows.ensure_aligned()['path'] == 'fast' and windows.calls == ['fit', 'align']  # no capture, no drag
    records['visible'] = [900, 0, 1860, 1152]  # moved by hand
    result = windows.ensure_aligned()
    assert result == {**result, 'path': 'full', 'reason': 'rect_changed'} and windows.calls.count('align') == 2
    assert AlignWindows(pid=999).ensure_aligned()['reason'] == 'pid_changed'


def test_lazy_layout_repair_runs_at_most_once(monkeypatch):
    monkeypatch.setattr(context_module, 'POLL_SECONDS', 0)
    repairs = []

    class Windows(FakeWindows):
        def ensure_aligned(self, **kwargs):
            repairs.append(kwargs)

    tree = [{'type': 'folder', 'title': '场景', 'children': [
        {'id': 'image-0001', 'type': 'image', 'title': '主窗口', 'filename': '0001.png', 'width': 200,
         'height': 160, 'window': 'main', 'shapes': [], 'children': []}]}]
    ctx = WeChatContext(Windows(frame(canvas())), tree)
    monkeypatch.setattr(ctx, 'is_visible', lambda view, update=False: None)
    monkeypatch.setattr(ctx, 'scenes', lambda update=False: [])
    with pytest.raises(SceneNotFound):
        ctx.wait_for('主窗口', timeout=0)
    with pytest.raises(SceneNotFound):
        ctx.wait_for('主窗口', timeout=0)
    assert repairs == [{'force': True, 'reason': 'scene_not_found'}]


def test_lazy_repair_skipped_when_a_scene_is_recognized(monkeypatch):
    class Windows(FakeWindows):
        def ensure_aligned(self, **kwargs):
            raise AssertionError('layout is fine when a known scene is visible')

    ctx = WeChatContext(Windows(frame(canvas())), [])
    monkeypatch.setattr(ctx, 'scenes', lambda update=False: [('主窗口', None)])
    assert ctx.repair_layout_once() is False


def test_periodic_check_fresh_record_does_not_capture(records):
    alignment.save_record('wxid_a', records, MEASURED, now=1000.0)

    def never(*args, **kwargs):
        raise AssertionError('fresh record must not take the lease or capture')
    result = alignment.periodic_check('wxid_a', 27364, 11339020, now=2000.0, hold=never, idle=never,
                                      windows_factory=never)
    assert result['status'] == 'fresh'


def test_periodic_check_stale_or_drifted_measures_under_lease(records):
    from contextlib import nullcontext
    alignment.save_record('wxid_a', records, MEASURED, now=0.0)
    seen = []

    class Windows:
        def __init__(self, account_id, pid, hwnd):
            pass

        def ensure_aligned(self, reason=None):
            seen.append(reason)
            return {'path': 'full', 'drags': {'divider_x': 0}}
    stale = alignment.periodic_check('wxid_a', 27364, 11339020, now=alignment.RECHECK_SECONDS + 1,
                                     hold=nullcontext, idle=lambda: 600, windows_factory=Windows)
    assert stale['status'] == 'full' and seen == ['stale']
    busy = alignment.periodic_check('wxid_a', 27364, 11339020, now=alignment.RECHECK_SECONDS + 1,
                                    hold=nullcontext, idle=lambda: 5, windows_factory=Windows)
    assert busy == {'status': 'skipped', 'reason': 'user_active', 'drift': 'stale'}

    def busy_lease():
        raise RuntimeError('resource_busy')
    skipped = alignment.periodic_check('wxid_a', 27364, 11339020, now=alignment.RECHECK_SECONDS + 1,
                                       hold=busy_lease, idle=lambda: 600, windows_factory=Windows)
    assert skipped['reason'] == 'lease_unavailable' and seen == ['stale']
    records['iconic'], records['visible'] = True, None
    assert alignment.periodic_check('wxid_a', 27364, 11339020)['reason'] == 'minimized'


@pytest.mark.parametrize('size', [(1600, 400), (400, 1600), (1200, 900)])
def test_preview_similarity_matches_cropped_extreme_preview_beside_caret(tmp_path, monkeypatch, size):
    """WeChat crops extreme-aspect drafts (2400x600 showed ~3.33:1, centre) and draws the caret beside it."""
    from types import SimpleNamespace
    from backend.core.messaging.wechat_vision import actions
    w, h = size
    source = np.full((h, w, 3), (255, 248, 240), np.uint8)
    step = max(w, h) // 12
    for i in range(0, max(w, h), step):
        color = (200, 130, 70 + i % 150)
        if w >= h:
            source[:, i:i + step // 2] = color
        else:
            source[i:i + step // 2] = color
    path = tmp_path / 'src.png'
    cv2.imencode('.png', source)[1].tofile(str(path))
    shown = actions.preview_crops(source, 3.33 if w >= h else 1 / 3.33)[2 if w != 1200 else 0]
    pw, ph = (200, 60) if w > h * 1.5 else (60, 200) if h > w * 1.5 else (160, 120)
    preview = cv2.resize(shown, (pw, ph), interpolation=cv2.INTER_AREA)
    region = np.full((280, 600, 3), 250, np.uint8)
    region[0:ph, 15:15 + pw] = preview
    region[0:ph + 2, 15 + pw + 2:15 + pw + 4] = (120, 200, 30)  # text caret
    frame = SimpleNamespace(image=region)
    monkeypatch.setattr(actions, '_draft_region', lambda ctx: (frame, (0, 0, 600, 280)))
    assert actions.image_preview_similarity(None, path) >= 90


def test_preview_crops_only_adds_crops_for_mismatched_aspect():
    from backend.core.messaging.wechat_vision.actions import preview_crops
    image = np.zeros((400, 1600, 3), np.uint8)
    assert len(preview_crops(image, 4.0)) == 1
    crops = preview_crops(image, 3.33)
    assert len(crops) == 4 and all(c.shape[:2] == (400, 1332) for c in crops[1:])


@pytest.mark.parametrize('visible,iconic,expected', [
    (False, False, ['tray', 'close']),     # closed to the tray: WeChat's own restore and close, never a raw show
    (True, True, ['show', 'minimize']),    # minimized
    (True, False, []),                     # already on screen
])
def test_open_shows_tray_hidden_main_window_and_restores_state(monkeypatch, visible, iconic, expected):
    import win32con
    import win32gui
    import win32process
    from backend.core.messaging.wechat_vision import window as window_module
    from backend.core.devices import window_capture_preview
    calls = []
    monkeypatch.setattr(window_capture_preview, 'set_dpi_awareness', lambda: None)
    monkeypatch.setattr(window_module, 'SETTLE_SECONDS', 0)
    monkeypatch.setattr(win32gui, 'EnumWindows', lambda fn, extra: fn(7, extra))
    monkeypatch.setattr(win32process, 'GetWindowThreadProcessId', lambda hwnd: (1, 42))
    monkeypatch.setattr(win32gui, 'IsWindowVisible', lambda hwnd: visible)
    monkeypatch.setattr(win32gui, 'IsIconic', lambda hwnd: iconic)
    monkeypatch.setattr(win32gui, 'GetClassName', lambda hwnd: 'Qt51514' + window_module.MAIN_CLASS_SUFFIX)
    monkeypatch.setattr(win32gui, 'GetWindowText', lambda hwnd: '微信')
    monkeypatch.setattr(win32gui, 'GetForegroundWindow', lambda: 7)
    names = {win32con.SW_SHOWNOACTIVATE: 'show', win32con.SW_HIDE: 'hide', win32con.SW_MINIMIZE: 'minimize'}
    monkeypatch.setattr(win32gui, 'ShowWindow', lambda hwnd, cmd: calls.append(names[cmd]))
    monkeypatch.setattr(window_module, 'restore_from_tray', lambda hwnd: calls.append('tray'))
    monkeypatch.setattr(window_module, 'close_overflow', lambda: None)
    monkeypatch.setattr(win32gui, 'PostMessage', lambda hwnd, msg, *a: calls.append({win32con.WM_CLOSE: 'close'}[msg]))
    with pytest.raises(RuntimeError):
        window_module.find_main_window(42) if not visible else (_ for _ in ()).throw(RuntimeError())
    with window_module.WeChatWindows.open('acct', pid=42, standard_size=None) as windows:
        assert windows.main_hwnd == 7
    assert calls == expected



@pytest.mark.parametrize('body_fails', [True, False])
def test_window_cleanup_keeps_first_failure_and_still_restores_minimized_state(monkeypatch, body_fails):
    import win32gui
    from backend.core.messaging.wechat_vision import window as api
    from backend.core.devices import window_capture_preview
    monkeypatch.setattr(window_capture_preview, 'set_dpi_awareness', lambda: None)
    monkeypatch.setattr(api, 'find_main_window', lambda *args, **kwargs: 7)
    monkeypatch.setattr(api, 'appex_windows', lambda: set())
    monkeypatch.setattr(api, 'close_overflow', lambda: None)
    monkeypatch.setattr(api, 'SETTLE_SECONDS', 0)
    monkeypatch.setattr(win32gui, 'IsWindowVisible', lambda _: True)
    monkeypatch.setattr(win32gui, 'IsIconic', lambda _: True)
    monkeypatch.setattr(win32gui, 'IsWindow', lambda _: True)
    monkeypatch.setattr(win32gui, 'GetForegroundWindow', lambda: 8)
    shown = []
    monkeypatch.setattr(win32gui, 'ShowWindow', lambda hwnd, mode: shown.append(mode))
    def restore_fails(*args):
        raise RuntimeError('secondary focus failure')
    monkeypatch.setattr(api.WeChatWindows, '_focus', restore_fails)
    original = ValueError('original download failure')
    expected = ValueError if body_fails else RuntimeError
    with pytest.raises(expected) as captured:
        with api.WeChatWindows.open('acct', pid=42, standard_size=None):
            if body_fails:
                raise original
    import win32con
    assert shown == [win32con.SW_SHOWNOACTIVATE, win32con.SW_MINIMIZE]
    if body_fails:
        assert captured.value is original
        assert 'secondary focus failure' in original.__notes__[0]
    else:
        assert 'secondary focus failure' in str(captured.value)


def test_tray_restore_waits_for_overflow_flyout_to_close(monkeypatch):
    import win32gui
    from backend.core.messaging.wechat_vision import window as window_module
    visible = iter([True, True, False])
    monkeypatch.setattr(win32gui, 'FindWindow', lambda cls, title: 5 if cls == window_module.TRAY_OVERFLOW_CLASS else 0)
    monkeypatch.setattr(win32gui, 'IsWindowVisible', lambda hwnd: next(visible))
    monkeypatch.setattr(window_module.time, 'sleep', lambda s: None)
    assert window_module.wait_overflow_hidden() is True
    monkeypatch.setattr(win32gui, 'IsWindowVisible', lambda hwnd: True)
    assert window_module.wait_overflow_hidden(timeout=0) is False


def test_close_overflow_toggles_chevron_and_verifies(monkeypatch):
    import win32gui
    from backend.core.messaging.wechat_vision import window as window_module
    clicks = []
    state = {'visible': True}
    monkeypatch.setattr(win32gui, 'FindWindow', lambda cls, title: 5 if cls == window_module.TRAY_OVERFLOW_CLASS else 0)
    monkeypatch.setattr(win32gui, 'IsWindowVisible', lambda hwnd: state['visible'])
    monkeypatch.setattr(window_module.time, 'sleep', lambda s: None)
    chevron = type('C', (), {'BoundingRectangle': 'rect'})()
    monkeypatch.setattr(window_module, 'overflow_chevron', lambda taskbar: chevron)

    def click(rect):
        clicks.append(rect)
        state['visible'] = False
    monkeypatch.setattr(window_module, '_tray_click', click)
    window_module.close_overflow('taskbar', timeout=0)
    assert clicks == ['rect']
    window_module.close_overflow('taskbar', timeout=0)  # already closed: no click
    assert clicks == ['rect']
    state['visible'] = True
    monkeypatch.setattr(window_module, '_tray_click', clicks.append)  # click has no effect
    with pytest.raises(RuntimeError, match='关不掉'):
        window_module.close_overflow('taskbar', timeout=0)


def test_search_box_found_by_placeholder_when_no_chat_is_open():
    from backend.core.messaging.wechat_vision.actions import search_box_by_text
    line = lambda t, x=77: {'text': t, 'x': x, 'y': 44, 'w': 50, 'h': 21}
    assert search_box_by_text([line('Q 搜索'), line('线上修道班考勤管理', 118)]) == (77, 44, 50, 21)
    assert search_box_by_text([line('搜索')]) == (77, 44, 50, 21)
    assert search_box_by_text([line('搜索'), line('搜索', 300)]) is None  # ambiguous: refuse
    assert search_box_by_text([line('搜索结果')]) is None



def test_near_white_page_preview_found_by_template_and_wrong_image_refused():
    from backend.core.messaging.wechat_vision.actions import preview_template_score
    rng = np.random.default_rng(1)
    page = np.full((1024, 1536, 3), 250, np.uint8)
    for _ in range(160):  # sparse dark "text" strokes on near-white paper
        x, y = int(rng.integers(40, 1480)), int(rng.integers(40, 980))
        cv2.rectangle(page, (x, y), (x + int(rng.integers(20, 60)), y + 6), (60, 60, 120), -1)
    screen = np.full((1151, 958, 3), 250, np.uint8)
    screen[809:809 + 133, 360:360 + 200] = cv2.resize(page, (200, 133), interpolation=cv2.INTER_AREA)
    screen[809:809 + 140, 565:567] = (90, 190, 30)  # caret
    region = (345, 809, 599, 280)
    assert preview_template_score(page, screen, region) >= 70
    other = np.full_like(page, 250)
    cv2.putText(other, 'other', (100, 500), cv2.FONT_HERSHEY_SIMPLEX, 10, (0, 0, 0), 20)
    assert preview_template_score(other, screen, region) < 70
    assert preview_template_score(cv2.flip(page, 1), screen, region) < 70


def test_open_refuses_when_tray_restore_fails(monkeypatch):
    import win32gui
    import win32process
    from backend.core.messaging.wechat_vision import window as window_module
    from backend.core.devices import window_capture_preview
    monkeypatch.setattr(window_capture_preview, 'set_dpi_awareness', lambda: None)
    monkeypatch.setattr(win32gui, 'EnumWindows', lambda fn, extra: fn(7, extra))
    monkeypatch.setattr(win32process, 'GetWindowThreadProcessId', lambda hwnd: (1, 42))
    monkeypatch.setattr(win32gui, 'IsWindowVisible', lambda hwnd: False)
    monkeypatch.setattr(win32gui, 'IsIconic', lambda hwnd: False)
    monkeypatch.setattr(win32gui, 'GetClassName', lambda hwnd: 'Qt51514' + window_module.MAIN_CLASS_SUFFIX)
    monkeypatch.setattr(win32gui, 'GetWindowText', lambda hwnd: '微信')
    monkeypatch.setattr(win32gui, 'GetForegroundWindow', lambda: 3)
    monkeypatch.setattr(win32gui, 'ShowWindow', lambda *a: pytest.fail('raw ShowWindow on a tray-hidden window'))

    def no_icon(hwnd):
        raise RuntimeError('微信托盘图标 0 个')
    monkeypatch.setattr(window_module, 'restore_from_tray', no_icon)
    with pytest.raises(RuntimeError, match='托盘图标'):
        with window_module.WeChatWindows.open('acct', pid=42, standard_size=None):
            pytest.fail('entered a window that is still hidden')


class _SendWindows:
    main_hwnd = 7

    def __init__(self, lands: bool):
        self.lands, self.draft, self.keys = lands, '', []

    def type_text(self, hwnd, text):
        if self.lands:
            self.draft += text

    def key(self, hwnd, vk, ctrl=False, shift=False):
        import win32con
        if vk == win32con.VK_RETURN and shift:
            self.keys.append((vk, 'shift'))
            self.draft += chr(10) if self.lands else ''
            return
        self.keys.append((vk, ctrl))
        if vk in (win32con.VK_RETURN, win32con.VK_DELETE):
            self.sent, self.draft = self.draft, ''


def _send_context(monkeypatch, lands):
    from backend.core.messaging.wechat_vision import actions
    windows = _SendWindows(lands)
    context = SimpleNamespace(windows=windows, frames=[], observe=lambda: [], click_box=lambda *a, **k: None)

    def wait_until(predicate, *, timeout=5.0, message=''):
        if not predicate(context):
            raise actions.SceneNotFound(message, [])
    context.wait_until = wait_until
    monkeypatch.setattr(actions, 'open_chat', lambda ctx, name, timeout=6.0: None)
    monkeypatch.setattr(actions, 'chat_title', lambda ctx: '三机互联')
    monkeypatch.setattr(actions, '_draft_region', lambda ctx: (None, (0, 0, 1, 1)))
    monkeypatch.setattr(actions, 'draft_is_empty', lambda ctx: windows.draft == '')
    return actions, context, windows


def test_send_text_refuses_enter_when_typing_never_reached_draft(monkeypatch):
    import win32con
    actions, context, windows = _send_context(monkeypatch, lands=False)
    with pytest.raises(actions.SceneNotFound, match='拒绝发送') as caught:
        actions.send_text(context, '三机互联', '[Win 夜测] 撤回测试')
    assert caught.value.committed is False
    assert (win32con.VK_RETURN, False) not in windows.keys


def test_send_text_presses_enter_once_after_text_lands(monkeypatch):
    import win32con
    actions, context, windows = _send_context(monkeypatch, lands=True)
    result = actions.send_text(context, '三机互联', '[Win 夜测] 撤回测试')
    assert result['committed'] is True and windows.keys.count((win32con.VK_RETURN, False)) == 1


def test_send_text_types_line_breaks_as_shift_enter(monkeypatch):
    import win32con
    actions, context, windows = _send_context(monkeypatch, lands=True)
    actions.send_text(context, '三机互联', 'a\n\nb\r\nc')
    assert windows.sent == 'a\n\nb\nc'
    assert windows.keys.count((win32con.VK_RETURN, 'shift')) == 3 and windows.keys[-1] == (win32con.VK_RETURN, False)


def test_sticker_grid_cells_and_fill():
    from backend.core.messaging.wechat_vision import actions
    assert actions.sticker_cell(0) == (82, 80) and actions.sticker_cell(5) == (82, 167.5)
    assert actions.sticker_cell(4)[0] == 82 + 4 * 87.5
    with pytest.raises(ValueError):
        actions.sticker_cell(-1)
    with pytest.raises(ValueError):
        actions.sticker_cell(30)
    image = np.full((514, 514, 3), 250, np.uint8)
    assert not actions.sticker_cell_filled(image, (82, 80))
    image[60:100, 62:102] = (0, 120, 255)
    image[80:100, 62:82] = 0
    assert actions.sticker_cell_filled(image, (82, 80))


def test_sticker_md5_from_archived_row():
    from backend.core.messaging.wechat_vision import actions
    row = {'message_content': '<?xml version="1.0"?><msg><emoji md5="7D3233A87E39CDD87A18A2791380CE9C" type="2" len="56311"/></msg>'}
    assert actions.sticker_md5(row) == '7d3233a87e39cdd87a18a2791380ce9c'
    assert actions.sticker_md5({'message_content': '<msg/>'}) is None


def test_send_sticker_refuses_when_cell_empty(monkeypatch):
    from backend.core.messaging.wechat_vision import actions
    clicks = []
    main = SimpleNamespace(hwnd=1, main=True, size=(1022, 1487))
    panel = SimpleNamespace(hwnd=2, main=False, size=(514, 514), image=np.full((514, 514, 3), 250, np.uint8))
    context = SimpleNamespace(windows=SimpleNamespace(click=lambda hwnd, x, y: clicks.append((hwnd, x, y))),
                              frames=[], observe=lambda: [main, panel], main_frame=main, ocr=lambda frame: [])
    monkeypatch.setattr(actions, 'open_chat', lambda ctx, name, timeout=6.0: None)
    monkeypatch.setattr(actions, 'draft_is_empty', lambda ctx: True)
    monkeypatch.setattr(actions, 'chat_title', lambda ctx: '三机互联')
    monkeypatch.setattr(actions, 'close_popups', lambda ctx: None)
    monkeypatch.setattr(actions.time, 'sleep', lambda s: None)
    with pytest.raises(actions.SceneNotFound, match='没有表情') as caught:
        actions.send_sticker(context, '三机互联', 0)
    assert caught.value.committed is False
    assert clicks[0] == (1, 366, 1452)
    assert (2, 82, 80) not in clicks


def _stripes(height=400, width=120, seed=7):
    rng = np.random.default_rng(seed)
    rows = rng.integers(0, 255, size=(height, 1), dtype=np.uint8)
    return np.repeat(np.repeat(rows, width, axis=1)[:, :, None], 3, axis=2)


def test_content_shift_measures_wheel_movement_both_ways():
    from backend.core.messaging.wechat_vision.actions import content_shift
    tall = _stripes(1000)
    before = tall[300:700]
    up = tall[240:640]  # wheel up: older content enters at the top, everything moves down 60px
    assert content_shift(before, before) == 0
    assert content_shift(before, up, 1) == 60
    assert content_shift(before, tall[350:750], -1) == 50
    assert content_shift(before, tall[0:400], 1) == 300
    assert content_shift(tall[400:800], tall[50:450], 1) is None  # overlap below min_overlap: unmeasurable


def test_scroll_page_sizes_rounds_from_measured_pixels(monkeypatch):
    from backend.core.messaging.wechat_vision import actions
    tall = _stripes(3000)
    state = {'top': 2000, 'calls': []}
    panel = SimpleNamespace(size=(120, 400), hwnd=1, image=None)

    def view():
        panel.image = tall[state['top']:state['top'] + 400].copy()
        return panel

    def scroll_messages(ctx, delta, *, settle=2.0, events=1):
        state['calls'].append(events)
        state['top'] = max(0, state['top'] - 5 * events)  # 5px per notch, like night10's ~50px/10 notches
        return view()
    ctx = SimpleNamespace(is_visible=lambda *a, **k: view(), shape=lambda *a: None,
                          _shape_box=lambda shape, size: (0, 0, 120, 400), frames=[])
    monkeypatch.setattr(actions, 'scroll_messages', scroll_messages)
    _, shift = actions.scroll_page(ctx)
    assert state['calls'][0] == actions.PAGE_START_NOTCHES and len(state['calls']) == 2
    assert shift >= int(400 * actions.PAGE_FRACTION) and state['calls'][1] <= actions.MAX_PAGE_NOTCHES

    state.update(top=20, calls=[])  # near the top: stops once the list no longer moves
    _, shift = actions.scroll_page(ctx)
    assert shift == 20 and state['calls'][-1] == actions.MAX_PAGE_NOTCHES  # stops once a round gains nothing


def test_stable_search_row_requires_one_unmoved_exact_row(monkeypatch):
    from backend.core.messaging.wechat_vision import actions
    popup = SimpleNamespace(size=(300, 400))
    batches = []
    ctx = SimpleNamespace(is_visible=lambda *a, **k: popup, frames=[])
    monkeypatch.setattr(actions, 'search_rows', lambda c, p, name: batches.pop(0))
    row = {'x': 10, 'y': 40, 'w': 80, 'h': 20}
    batches[:] = [[row], [dict(row, y=140)]]  # 搜一搜 suggestions loaded and pushed the row down
    assert actions.stable_search_row(ctx, '文件传输助手', pause=0) is None
    batches[:] = [[row], [dict(row)]]
    assert actions.stable_search_row(ctx, '文件传输助手', pause=0) == (popup, row)
    batches[:] = [[row, dict(row, y=90)]]
    with pytest.raises(SceneNotFound):
        actions.stable_search_row(ctx, '文件传输助手', pause=0)


def test_unnamed_group_opens_verified_member_title_from_session_list(monkeypatch):
    from backend.core.messaging.wechat_vision import actions

    title, clicks = ['另一个聊天'], []
    row = {'text': '代号 4101、群友 18:54', 'x': 108, 'y': 86, 'w': 108, 'h': 15}
    frame = SimpleNamespace()

    def click(clicked_frame, box):
        clicks.append((clicked_frame, box))
        title[0] = '代号4101, 群友 (3)'

    def wait(predicate, **kwargs):
        assert predicate(ctx)

    ctx = SimpleNamespace(observe=lambda: None, click_box=click, wait_until=wait)
    monkeypatch.setattr(actions, '_check_list_safe', lambda _: None)
    monkeypatch.setattr(actions, '_session_list', lambda _: (frame, [row]))
    monkeypatch.setattr(actions, 'close_popups', lambda _: None)
    monkeypatch.setattr(actions, 'chat_title', lambda _: title[0])
    assert not actions.is_member_title('代号4101 (3)', ('代号4101', '群友🍭'))
    actions.open_chat(ctx, '代号4101、群友🍭', group_members=('代号4101', '群友🍭'))
    assert clicks == [(frame, (108, 86, 108, 15))]


def test_open_chat_without_stable_row_clears_search_and_never_clicks_a_result(monkeypatch):
    from backend.core.messaging.wechat_vision import actions
    calls = []

    class Ctx:
        windows = SimpleNamespace(main_hwnd=1, type_text=lambda hwnd, text: calls.append(('type', text)))
        main_frame = SimpleNamespace(size=(958, 1151))

        def observe(self):
            pass

        def ocr(self, frame, box):
            return [{'text': '搜索', 'x': 80, 'y': 20, 'w': 24, 'h': 15}]

        def wait_until(self, predicate, *, timeout, message):
            raise SceneNotFound(message, [])

        def click_box(self, frame, box):
            calls.append(('click', frame, box))
    monkeypatch.setattr(actions, 'chat_title', lambda ctx: '三机互联')
    monkeypatch.setattr(actions, 'close_popups', lambda ctx: calls.append('esc'))
    with pytest.raises(SceneNotFound):
        actions.open_chat(Ctx(), '文件传输助手')
    assert calls == ['esc', ('click', Ctx.main_frame, (80, 20, 24, 15)), ('type', '文件传输助手'), 'esc']


def test_guard_appex_closes_new_appex_window_and_aborts(monkeypatch):
    from backend.core.messaging.wechat_vision import window as window_module
    import win32gui
    posted = []
    monkeypatch.setattr(window_module, 'appex_windows', lambda: {11, 12})
    monkeypatch.setattr(win32gui, 'PostMessage', lambda hwnd, msg, w, l: posted.append(hwnd))
    monkeypatch.setattr(win32gui, 'GetClassName', lambda hwnd: 'Chrome_WidgetWin_0')
    monkeypatch.setattr(win32gui, 'GetWindowText', lambda hwnd: '微信')
    windows = window_module.WeChatWindows('a', 1, 2)
    windows.guard_appex()  # no baseline: guard off
    windows.appex_baseline = {11}
    with pytest.raises(window_module.AppExWindowOpened):
        windows.guard_appex()
    assert posted == [12]
    with pytest.raises(window_module.AppExWindowOpened):
        windows.click(2, 5, 5)  # checked before any input


def test_send_voice_is_unwired_skeleton():
    from backend.core.messaging.wechat_vision import actions
    with pytest.raises(ValueError):
        actions.send_voice(None, '三机互联')
    with pytest.raises(ValueError):
        actions.send_voice(None, '三机互联', tts_text='a', wav_path='b.wav')
    with pytest.raises(NotImplementedError, match='麦克风'):
        actions.send_voice(None, '三机互联', tts_text='Win 夜测 语音条')

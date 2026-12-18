"""Regression contracts: a small deviation must not reflow unrelated windows."""
import pytest
from types import SimpleNamespace
from backend.core.runtime import desktop_layout as layout
from backend.core.runtime.desktop_layout import layout_changes, calculate_work_rects, align_top_right, right_half


def test_aligned_layout_has_no_native_actions():
    assert layout_changes({'windows': [{'hwnd': 1, 'verified': True}],
                           'browsers': [{'hwnd': 2, 'maximized': True}],
                           'layer_violations': []}) == {'move': [], 'maximize': [], 'lower': []}


def test_one_displaced_window_does_not_touch_aligned_windows():
    changes = layout_changes({'windows': [{'hwnd': 1, 'verified': True},
                                          {'hwnd': 2, 'verified': False}],
                              'browsers': [], 'layer_violations': []})
    assert changes == {'move': [2], 'maximize': [], 'lower': []}


def test_layer_only_drift_does_not_move_or_raise_work_windows():
    changes = layout_changes({'windows': [{'hwnd': 1, 'verified': True},
                                          {'hwnd': 2, 'verified': True}],
                              'browsers': [{'hwnd': 3, 'maximized': True}],
                              'layer_violations': [{'front': 1, 'back': 3},
                                                   {'front': 2, 'back': 3}]})
    assert changes == {'move': [], 'maximize': [], 'lower': [3]}


def test_only_unmaximized_browser_is_maximized():
    changes = layout_changes({'windows': [],
                              'browsers': [{'hwnd': 1, 'maximized': True},
                                           {'hwnd': 2, 'maximized': False}],
                              'layer_violations': []})
    assert changes == {'move': [], 'maximize': [2], 'lower': []}


@pytest.mark.parametrize('work', [(0, 0, 2048, 1488), (0, 0, 3840, 2488),
                                 (-1920, 48, 0, 1080), (200, -1200, 2121, -121)])
def test_work_partition_tiles_arbitrary_resolution_and_monitor_origin(work):
    rects = calculate_work_rects(work)
    left, top, right, bottom = work
    codex, upper, lower = (rects[k] for k in ['Codex', 'code4101', 'code4102'])
    assert codex[0:2] == (left, top) and codex[3] == bottom
    assert abs((codex[2]-left)*2 - (right-left)) <= 1
    assert upper[0] == lower[0] == codex[2]
    assert upper[2] == lower[2] == right
    assert upper[1] == top and lower[3] == bottom
    assert upper[3] == lower[1]
    assert abs((upper[3]-top)*2 - (bottom-top)) <= 1


@pytest.mark.parametrize('work', [(0, 0, 2048, 1488), (0, 0, 3840, 2488),
                                 (-1920, 48, 0, 1080), (200, -1200, 2121, -121)])
def test_right_half_matches_codex_complement(work):
    left, top, right, bottom = work
    shared = right_half(work)
    codex = calculate_work_rects(work)['Codex']
    assert shared[1:] == (top, right, bottom)
    assert shared[0] == codex[2]
    assert abs((shared[0]-left)*2 - (right-left)) <= 1


@pytest.mark.parametrize('work', [(0, 0, 2048, 1488), (0, 48, 3840, 2488),
                                 (-1920, 0, 0, 1080)])
def test_right_anchor_preserves_app_size_on_every_monitor(work):
    l, t, r, b = align_top_right(work, (736, 1339))
    assert (r-l, b-t) == (736, 1339)
    assert (t, r) == (work[1], work[2])


@pytest.mark.parametrize('work,minimums,upper_bottom,lower_top', [
    ((0, 0, 1920, 1032), {'code4101': (498, 534), 'code4102': (426, 438)}, 534, 534),
    ((0, 0, 1920, 1032), {'code4101': (498, 438), 'code4102': (426, 534)}, 498, 498),
    ((-1920, 48, 0, 1080), {'code4101': (498, 600), 'code4102': (426, 600)}, 648, 480),
])
def test_small_screen_respects_app_minimums_without_aborting(work, minimums, upper_bottom, lower_top):
    rects = layout.calculate_wechat_rects(work, minimums)
    assert rects['code4101'][3] == upper_bottom
    assert rects['code4102'][1] == lower_top
    for label, rect in rects.items():
        assert rect[2] == work[2]
        assert rect[2]-rect[0] >= minimums[label][0]
        assert rect[3]-rect[1] >= minimums[label][1]


def test_large_screen_keeps_equal_wechat_rows():
    work = (0, 0, 3840, 2488)
    rects = layout.calculate_wechat_rects(work, {'code4101': (498, 534), 'code4102': (426, 438)})
    assert rects == {k: v for k, v in calculate_work_rects(work).items() if k != 'Codex'}


def test_right_half_covers_codex_right_edge_to_screen_edge():
    work = (0, 0, 3840, 2488)
    assert layout.right_half(work) == (1920, 0, 3840, 2488)
    assert layout.right_half(work) == (calculate_work_rects(work)['Codex'][2],
                                       work[1], work[2], work[3])


@pytest.mark.parametrize('work,expected', [
    ((0, 0, 2048, 1488), (1024, 0, 2048, 1488)),
    ((-1920, 48, 0, 1080), (-960, 48, 0, 1080)),
])
def test_right_half_respects_monitor_origin(work, expected):
    assert layout.right_half(work) == expected


@pytest.mark.parametrize('maximized,actual,expected', [
    (False, (0, 0, 3840, 2560), True),
    (True, (0, 0, 3840, 2560), False),
    (False, (0, 0, 1920, 2488), False),
])
def test_fullscreen_is_distinct_from_maximized_and_half_screen(monkeypatch, maximized, actual, expected):
    monkeypatch.setattr(layout, 'is_maximized', lambda h: maximized)
    monkeypatch.setattr(layout, 'win32gui', SimpleNamespace(IsIconic=lambda h: False), raising=False)
    monkeypatch.setattr(layout, 'win32api', SimpleNamespace(
        MonitorFromWindow=lambda h, f: 1,
        GetMonitorInfo=lambda h: {'Monitor': (0, 0, 3840, 2560)}), raising=False)
    monkeypatch.setattr(layout, 'get_extended_frame_bounds', lambda h: actual, raising=False)
    assert layout.is_app_fullscreen(1) is expected


@pytest.mark.parametrize('states,expected', [([False], True), ([True, False], True), ([True] * 11, False)])
def test_fullscreen_exit_sends_one_shortcut_and_never_toggles_again(monkeypatch, states, expected):
    observations = iter(states)
    messages, gates = [], []
    monkeypatch.setattr(layout, 'is_app_fullscreen', lambda h: next(observations))
    monkeypatch.setattr(layout, 'win32gui', SimpleNamespace(PostMessage=lambda *args: messages.append(args)), raising=False)
    monkeypatch.setattr(layout, 'win32con', SimpleNamespace(WM_KEYDOWN=256, WM_KEYUP=257, VK_F11=122), raising=False)
    monkeypatch.setattr(layout.time, 'sleep', lambda seconds: None)
    assert layout.exit_codex_fullscreen(1, lambda: gates.append(True)) is expected
    assert len(messages) == (0 if states == [False] else 2)
    assert len(gates) == len(messages)


def test_single_account_wechat_uses_vision_standard_size():
    from backend.core.messaging.wechat_vision.window import STANDARD_SIZE
    work = (0, 0, 1920, 1152)
    rect = layout.wechat_standard_rect(work)
    assert rect == (960, 0, 960 + STANDARD_SIZE[0], STANDARD_SIZE[1])
    assert rect == (960, 0, 1920, 1152)  # the everyday right half of the 1920x1152 work area
    assert layout.wechat_standard_rect((0, 0, 1920, 1032)) == (960, 0, 1920, 1032)
    assert layout.wechat_standard_rect((0, 0, 2048, 1488)) == (1024, 0, 2048, 1488)



def test_three_screen_selects_leftmost_monitor_regardless_of_enumeration_order():
    center = {'Monitor': (0, 0, 3840, 2560), 'Work': (0, 0, 3840, 2488)}
    right = {'Monitor': (3840, 0, 5280, 2560), 'Work': (3840, 0, 5280, 2512)}
    left = {'Monitor': (-1440, 0, 0, 2560), 'Work': (-1440, 0, 0, 2500)}
    mode, monitor = layout.select_layout_monitor([center, right, left], center)
    assert mode == 'three-screen'
    assert monitor['Work'] == (-1440, 0, 0, 2500)
    assert layout.select_layout_monitor([center], center) == ('single-screen', center)
    assert layout.select_layout_monitor([center, right], center) == ('single-screen', center)


def test_three_screen_left_screen_rects_share_upper_half_and_mumu_anchors_top_right():
    work = (-1440, 0, 0, 2500)
    rects = layout.three_screen_rects(work, emulator_size=(720, 1280))
    assert rects == {
        'Codex': (-1440, 0, 0, 1250),
        'browser': (-1440, 0, 0, 1250),
        'code4102': (-1440, 1250, 0, 2500),
        'MuMu': (-720, 0, 0, 1280),
    }


def test_wechat_target_rect_uses_left_lower_half_on_three_screen(monkeypatch):
    monitors = [
        {'Monitor': (0, 0, 3840, 2560), 'Work': (0, 0, 3840, 2488)},
        {'Monitor': (3840, 0, 5280, 2560), 'Work': (3840, 0, 5280, 2512)},
        {'Monitor': (-1440, 0, 0, 2560), 'Work': (-1440, 0, 0, 2500)},
    ]
    monkeypatch.setattr(layout, 'display_snapshot', lambda: monitors)
    assert layout.wechat_target_rect((-1440, 0, 0, 2500)) == (-1440, 1250, 0, 2500)
    assert layout.wechat_target_rect((0, 0, 3840, 2488)) == (1920, 0, 3840, 2488)
    monkeypatch.setattr(layout, 'display_snapshot', lambda: monitors[:1])
    assert layout.wechat_target_rect((-1440, 0, 0, 2500)) == (-720, 0, 0, 2500)


def test_three_screen_plan_arranges_only_left_screen_windows(monkeypatch):
    center = {'Monitor': (0, 0, 3840, 2560), 'Work': (0, 0, 3840, 2488)}
    right = {'Monitor': (3840, 0, 5280, 2560), 'Work': (3840, 0, 5280, 2512)}
    left = {'Monitor': (-1440, 0, 0, 2560), 'Work': (-1440, 0, 0, 2500)}
    info_by_handle = {101: center, 102: left, 103: right}
    handle_by_hwnd = {10: 102, 11: 102, 12: 102, 13: 101, 14: 102}

    def window(hwnd, pid, process_name, class_name, title):
        return SimpleNamespace(hwnd=hwnd, pid=pid, process_name=process_name,
                               class_name=class_name, title=title, is_visible=True)

    windows = [
        window(10, 10, 'chatgpt.exe', 'Chrome_WidgetWin_1', 'Codex'),
        window(11, 11, 'weixin.exe', 'Qt51514QWindowIcon', '微信'),
        window(12, 12, 'chrome.exe', 'Chrome_WidgetWin_1', 'Chrome'),
        window(13, 13, 'chrome.exe', 'Chrome_WidgetWin_1', 'Center Chrome'),
        window(14, 14, 'mumunxdevice.exe', 'Qt51514QWindowIcon', 'MuMu'),
    ]
    monkeypatch.setattr(layout, 'WindowWalker',
                        lambda select=True: SimpleNamespace(iter=lambda: iter(windows)),
                        raising=False)
    monkeypatch.setattr(layout, 'display_snapshot', lambda: [center, right, left])
    monkeypatch.setattr(layout, 'list_live_accounts',
                        lambda: [{'account_id': 'wxid_gxgjjgft1oj722', 'pid': 11}],
                        raising=False)
    monkeypatch.setattr(layout, 'get_extended_frame_bounds',
                        lambda hwnd: (-1000, 100, -280, 1380) if hwnd == 14 else None,
                        raising=False)
    monkeypatch.setattr(layout, 'win32api', SimpleNamespace(
        MonitorFromWindow=lambda hwnd, flag: handle_by_hwnd.get(hwnd, 101),
        GetMonitorInfo=lambda handle: info_by_handle[handle],
        EnumDisplayMonitors=lambda: [],
    ), raising=False)
    monkeypatch.setattr(layout, 'win32con',
                        SimpleNamespace(GW_OWNER=4, MONITOR_DEFAULTTONEAREST=2), raising=False)
    monkeypatch.setattr(layout, 'win32gui', SimpleNamespace(
        IsIconic=lambda hwnd: False,
        GetWindow=lambda hwnd, kind: 0,
    ), raising=False)

    monitor, items, browsers, background, skipped = layout.plan_layout()
    assert monitor['Work'] == (-1440, 0, 0, 2500)
    assert [(label, w.hwnd, rect) for label, w, rect in items] == [
        ('Codex', 10, (-1440, 0, 0, 1250)),
        ('code4102', 11, (-1440, 1250, 0, 2500)),
        ('Chrome', 12, (-1440, 0, 0, 1250)),
        ('MuMu', 14, (-720, 0, 0, 1280)),
    ]
    assert browsers == [] and background == []
    assert skipped == []


def test_hourly_wechat_vision_check_reports_each_account():
    calls = []

    def check(account_id, pid, hwnd):
        calls.append((account_id, pid, hwnd))
        return {'status': 'fresh'}
    result = layout.check_wechat_vision_alignment(
        {'code4102': 'wxid_x', 'other': 'wxid_y'}, check=check,
        accounts=[{'account_id': 'wxid_x', 'pid': 7}], find_window=lambda pid: 70 + pid)
    assert result == {'code4102': {'status': 'fresh'}, 'other': {'status': 'skipped', 'reason': 'offline'}}
    assert calls == [('wxid_x', 7, 77)]

    def broken(account_id, pid, hwnd):
        raise RuntimeError('capture failed')
    failed = layout.check_wechat_vision_alignment({'code4102': 'wxid_x'}, check=broken,
                                                  accounts=[{'account_id': 'wxid_x', 'pid': 7}],
                                                  find_window=lambda pid: 1)
    assert failed['code4102']['status'] == 'error'

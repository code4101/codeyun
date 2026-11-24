"""Regression tests for delayed foreground changes caused by WeChat downloads."""
from types import SimpleNamespace

import pytest

from backend.core.messaging.wechat_vision import actions


@pytest.fixture
def desktop(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(actions.time, 'monotonic', lambda: now[0])
    monkeypatch.setattr(actions.time, 'sleep', lambda seconds: now.__setitem__(0, now[0] + seconds))
    return now


def test_nested_file_restores_exact_record_after_delayed_external_open(desktop, monkeypatch):
    outer, inner = (SimpleNamespace(hwnd=hwnd, size=(500, 700)) for hwnd in (2, 3))
    opened, restored = [], []

    def restore(hwnd):
        if opened and desktop[0] >= 2.5 and not restored:
            restored.append((hwnd, desktop[0]))
            return True
        return False

    def click(frame, box):
        opened.append(frame.hwnd)

    line = {'x': 1, 'y': 2, 'w': 3, 'h': 4, 'text': 'report.xlsx'}
    ctx = SimpleNamespace(windows=SimpleNamespace(restore_download_focus=restore),
        _shape_box=lambda *args: (0, 0, 500, 700), shape=lambda *args: None,
        ocr=lambda *args: [line], observe=lambda: [outer, inner], click_box=click)
    entry = {'file_name': 'report.xlsx'}
    assert actions.download_record_files(ctx, inner, [entry], lambda: False,
                                        file_complete=lambda _: bool(opened)) == ['report.xlsx']
    assert opened == [3]
    assert restored == [(3, 2.5)]
    assert desktop[0] == 3.5  # focus recovered and settled; no need to wait the full 5s


def test_image_keeps_its_new_viewer_and_restores_chat_after_download(desktop):
    chat, viewer = (SimpleNamespace(hwnd=hwnd) for hwnd in (1, 4))
    state = {'foreground': 1, 'opened': False, 'pressed': False, 'download_ready_at': None}
    restored = []

    def restore(hwnd):
        if state['foreground'] != hwnd:
            restored.append(hwnd)
            state['foreground'] = hwnd
            return True
        return False

    def click(frame, box):
        if frame is chat:
            state.update(opened=True, foreground=viewer.hwnd)
        else:
            assert state['foreground'] == viewer.hwnd
            state.update(pressed=True, foreground=99, download_ready_at=desktop[0] + 1.5)

    def close(hwnd):
        assert hwnd == viewer.hwnd
        state.update(opened=False, foreground=99)

    line = {'x': 1, 'y': 2, 'w': 3, 'h': 4}
    ctx = SimpleNamespace(windows=SimpleNamespace(restore_download_focus=restore, close=close),
        observe=lambda: [chat, viewer] if state['opened'] else [chat],
        is_visible=lambda *a, **k: viewer if state['opened'] else None,
        click_box=click, find_text=lambda *args, **kwargs: [line])
    ctx.wait_until = lambda check, **kwargs: check(SimpleNamespace(frames=ctx.observe()))
    bubble = SimpleNamespace(box=(1, 2, 3, 4), similarity=98)
    result = actions.open_image_original(ctx, chat, bubble,
        complete=lambda: state['pressed'] and desktop[0] >= state['download_ready_at'])
    assert result['original_button_pressed']
    assert restored == [viewer.hwnd, chat.hwnd]
    assert not state['opened']

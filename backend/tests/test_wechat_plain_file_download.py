"""An ordinary file is downloaded through an explicit menu, never opened."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from backend.core.messaging.wechat_vision import actions


@pytest.fixture
def download_scene(monkeypatch):
    line = {'text': 'report.xlsx', 'x': 10, 'y': 20, 'w': 100, 'h': 20}
    choice = {**line, 'text': '下载'}
    panel = SimpleNamespace(hwnd=1, size=(500, 500))
    menu = SimpleNamespace(hwnd=2)
    ready = [False]
    ctx = SimpleNamespace(frames=[], windows=SimpleNamespace(click=Mock()),
        is_visible=lambda *a, **k: panel, shape=lambda *a: None,
        _shape_box=lambda *a: (0, 0, 500, 500), ocr=lambda frame: [choice],
        click_box=Mock(side_effect=lambda *a: ready.__setitem__(0, True)))
    jump, cleanup = Mock(), Mock()
    monkeypatch.setattr(actions, 'jump_to_message', jump)
    monkeypatch.setattr(actions, '_message_lines', lambda *a: [line])
    monkeypatch.setattr(actions, '_wait_popup', lambda *a, **k: menu)
    monkeypatch.setattr(actions, 'close_popups', cleanup)
    return ctx, ready, jump, cleanup


def test_download_only_clicks_explicit_download_menu(download_scene):
    ctx, ready, jump, cleanup = download_scene
    result = actions.download_file(ctx, 'room', 'report.xlsx', lambda: ready[0])
    jump.assert_called_once()
    assert ctx.windows.click.call_args.kwargs == {'button': 'right'}
    assert ctx.click_box.call_args.args[0].hwnd == 2
    assert result == {'already_downloaded': False}
    cleanup.assert_called_once()


def test_cached_file_never_opens_history_or_menu(download_scene):
    ctx, ready, jump, cleanup = download_scene
    ready[0] = True
    assert actions.download_file(ctx, 'room', 'report.xlsx', lambda: ready[0])['already_downloaded']
    jump.assert_not_called()
    ctx.windows.click.assert_not_called()


def test_no_download_menu_never_opens_file(download_scene, monkeypatch):
    ctx, ready, _, cleanup = download_scene
    monkeypatch.setattr(actions, '_wait_popup', lambda *a, **k: None)
    with pytest.raises(actions.SceneNotFound, match='下载'):
        actions.download_file(ctx, 'room', 'report.xlsx', lambda: ready[0])
    ctx.click_box.assert_not_called()
    cleanup.assert_called_once()


def test_background_download_finishing_during_search_skips_click(download_scene):
    ctx, ready, jump, cleanup = download_scene
    jump.side_effect = lambda *a, **k: ready.__setitem__(0, True)
    assert actions.download_file(ctx, 'room', 'report.xlsx', lambda: ready[0])['already_downloaded']
    ctx.windows.click.assert_not_called()
    cleanup.assert_called_once()

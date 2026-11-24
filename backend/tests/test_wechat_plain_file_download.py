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
    ctx = SimpleNamespace(frames=[], windows=SimpleNamespace(click=Mock(), restore_download_focus=lambda hwnd: False),
        is_visible=lambda *a, **k: panel, shape=lambda *a: None,
        _shape_box=lambda *a: (0, 0, 500, 500), ocr=lambda frame: [choice],
        click_box=Mock(side_effect=lambda *a: ready.__setitem__(0, True)))
    monkeypatch.setattr(actions, 'DOWNLOAD_COMMAND_SETTLE', 0)
    locate, cleanup = Mock(return_value=(panel, (0, 0, 500, 500), line)), Mock()
    monkeypatch.setattr(actions, 'locate_message', locate)
    monkeypatch.setattr(actions, '_message_lines', lambda *a: [line])
    monkeypatch.setattr(actions, '_wait_popup', lambda *a, **k: menu)
    monkeypatch.setattr(actions, 'close_popups', cleanup)
    return ctx, ready, locate, cleanup


def test_download_only_clicks_explicit_download_menu(download_scene):
    ctx, ready, locate, cleanup = download_scene
    result = actions.download_file(ctx, 'room', 'report.xlsx', lambda: ready[0])
    locate.assert_called_once()
    assert locate.call_args.kwargs['jump'] == ('room', 'report.xlsx')
    assert ctx.windows.click.call_args.kwargs == {'button': 'right'}
    assert ctx.click_box.call_args.args[0].hwnd == 2
    assert result == {'already_downloaded': False}
    cleanup.assert_called_once()


def test_cached_file_never_locates_or_opens_menu(download_scene):
    ctx, ready, locate, cleanup = download_scene
    ready[0] = True
    assert actions.download_file(ctx, 'room', 'report.xlsx', lambda: ready[0])['already_downloaded']
    locate.assert_not_called()
    ctx.windows.click.assert_not_called()


def test_no_download_menu_never_opens_file(download_scene, monkeypatch):
    ctx, ready, _, cleanup = download_scene
    monkeypatch.setattr(actions, '_wait_popup', lambda *a, **k: None)
    with pytest.raises(actions.SceneNotFound, match='下载'):
        actions.download_file(ctx, 'room', 'report.xlsx', lambda: ready[0])
    ctx.click_box.assert_not_called()
    cleanup.assert_called_once()


def test_background_download_finishing_during_locate_skips_click(download_scene):
    ctx, ready, locate, cleanup = download_scene
    located = locate.return_value

    def finish_while_locating(*args, **kwargs):
        ready[0] = True
        return located

    locate.side_effect = finish_while_locating
    assert actions.download_file(ctx, 'room', 'report.xlsx', lambda: ready[0])['already_downloaded']
    ctx.windows.click.assert_not_called()
    cleanup.assert_called_once()

def test_split_long_filename_is_one_unique_file_card():
    file_name = '界面设计模式 第2版 (Jenifer Tidwell) (z-library.sk, 1lib.sk, z-lib.sk).pdf'
    lines = [
        {'text': '界面设计模式 第2版(Jenifer', 'x': 415, 'y': 699, 'w': 179, 'h': 14, 'bubble': 7},
        {'text': 'Tidwell) (z-library.....sk).pdf', 'x': 414, 'y': 716, 'w': 181, 'h': 17, 'bubble': 7},
        {'text': 'PDF', 'x': 608, 'y': 721, 'w': 28, 'h': 15, 'bubble': 7},
        {'text': '138.2M 未下载', 'x': 415, 'y': 740, 'w': 89, 'h': 14, 'bubble': 7},
    ]
    hit = actions.file_card_line(lines, file_name)
    assert hit['text'].startswith('界面设计模式 第2版(Jenifer\nTidwell)')
    assert hit['y'] == 699 and hit['h'] == 34

"""Auto-downloaded entries must never be opened just because a sibling is pending."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from backend.core.messaging.wechat_vision import actions


@pytest.mark.parametrize('arrives', ['before_ocr', 'during_ocr'])
def test_auto_downloaded_file_is_skipped_while_sibling_still_pending(monkeypatch, arrives):
    record = SimpleNamespace(hwnd=2, size=(500, 700))
    entries = [{'data_index': 0, 'file_name': 'large.zip'},
               {'data_index': 1, 'file_name': 'small.xlsx'}]
    ready, clicked, inspected = set(), [], []
    clock = [0.0]
    monkeypatch.setattr(actions.time, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(actions.time, 'sleep', lambda seconds: clock.__setitem__(0, clock[0] + seconds))
    monkeypatch.setattr(actions, '_record_window', lambda ctx: record)
    line = {'x': 10, 'y': 20, 'w': 100, 'h': 20}

    def locate(lines, name):
        inspected.append(name)
        if name == 'small.xlsx':
            ready.add(1)  # its background download finishes during OCR
        return line

    def click(*args):
        clicked.append('large.zip')
        if arrives == 'before_ocr':
            ready.add(1)  # small file finishes while large one is still downloading

    monkeypatch.setattr(actions, '_file_line', locate)
    ctx = SimpleNamespace(windows=SimpleNamespace(close=Mock()),
        _shape_box=lambda *args: (0, 0, 500, 700), shape=lambda *args: None,
        ocr=lambda *args: [], observe=lambda: [record], click_box=click)
    result = actions.download_record_files(ctx, record, entries, lambda: False,
        file_complete=lambda entry: entry['data_index'] in ready, timeout=0)
    assert result == clicked == ['large.zip']
    assert inspected == (['large.zip'] if arrives == 'before_ocr' else ['large.zip', 'small.xlsx'])


def test_wait_finishes_when_current_file_is_ready_even_with_pending_sibling(monkeypatch):
    record = SimpleNamespace(hwnd=2, size=(500, 700))
    entry = {'data_index': 0, 'file_name': 'small.xlsx'}
    clicked = []
    monkeypatch.setattr(actions, '_record_window', lambda ctx: record)
    monkeypatch.setattr(actions, '_file_line', lambda *args: {'x': 1, 'y': 1, 'w': 2, 'h': 2})
    monkeypatch.setattr(actions.time, 'sleep', Mock(side_effect=AssertionError('must not wait for sibling')))
    ctx = SimpleNamespace(windows=SimpleNamespace(close=Mock()),
        _shape_box=lambda *args: (0, 0, 500, 700), shape=lambda *args: None,
        ocr=lambda *args: [], observe=lambda: [record], click_box=lambda *args: clicked.append(entry))
    assert actions.download_record_files(ctx, record, [entry], lambda: False,
        file_complete=lambda item: bool(clicked)) == ['small.xlsx']

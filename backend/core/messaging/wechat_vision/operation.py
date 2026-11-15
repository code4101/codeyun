"""Shared GUI operation control and bounded evidence from already observed frames.

No polling thread and no diagnostic GUI input: the executor checks cancellation
at observation/input boundaries, and failures retain the last cached scene.
"""
from __future__ import annotations

import json
import logging
import sys
import time
from contextlib import contextmanager

logger = logging.getLogger(__name__)


@contextmanager
def preserve_action_failure():
    """In finally blocks, cleanup failure cannot replace the first error/receipt."""
    primary = sys.exception()
    try:
        yield
    except Exception as cleanup:
        if primary is None:
            raise
        primary.add_note(f'GUI 收尾失败：{type(cleanup).__name__}: {cleanup}')
        logger.warning('WeChat GUI cleanup failed after %s: %s', type(primary).__name__, cleanup)


class OperationSignal:
    """Event-compatible cancellation, durable job checks and an absolute budget.

    Callback exceptions retain their type (in particular LocalJobCancelledError).
    A timeout raises distinctly; it must never look like a successful early exit.
    wait() checks callbacks in bounded slices, even when the event stays unset.
    """

    def __init__(self, event, check=None, *, deadline: float | None = None):
        self.event, self.check, self.deadline = event, check, deadline

    def is_set(self):
        if self.check:
            self.check()
        if self.event.is_set():
            return True
        if self.deadline is not None and time.monotonic() >= self.deadline:
            raise TimeoutError('微信 GUI 操作总时限已到，已停止继续操作')
        return False

    def wait(self, timeout):
        end = time.monotonic() + max(0, timeout)
        while True:
            if self.is_set():
                return True
            remaining = end - time.monotonic()
            if remaining <= 0:
                return False
            self.event.wait(min(0.1, remaining))


def retain_scene_failure(error: Exception, owner: str) -> str | None:
    """Eight rotating slots, at most four 1024x768 JPEGs per slot; no fresh capture.

    Reused by all GUI actions. A nested action's original evidence wins over
    later cleanup failures, so diagnostics describe the first failure scene.
    """
    if existing := getattr(error, 'gui_diagnostics', None):
        return existing
    frames = getattr(error, 'frames', None)
    if not frames:
        return None
    from PIL import Image
    from backend.core.temp_paths import codeyun_temp_root
    root = codeyun_temp_root('wechat-gui-failures') / f'slot-{int(time.time()) % 8}'
    root.mkdir(parents=True, exist_ok=True)
    items = []
    for index, frame in enumerate(frames[:4]):
        image = Image.fromarray(frame.image[:, :, :3][:, :, ::-1])
        image.thumbnail((1024, 768))
        path = root / f'frame-{index}.jpg'
        image.save(path, quality=75)
        items.append({'hwnd': frame.hwnd, 'title': frame.title, 'class': frame.cls,
                      'main': frame.main, 'path': str(path)})
    path = root / 'failure.json'
    temporary = root / 'failure.json.tmp'
    temporary.write_text(json.dumps({'observed_at': time.time(), 'owner': owner,
        'error_type': type(error).__name__, 'error': str(error)[:2000], 'frames': items},
        ensure_ascii=False), encoding='utf-8')
    temporary.replace(path)
    error.gui_diagnostics = str(path)
    diagnostics = getattr(error, 'diagnostics', None)
    error.diagnostics = {**(diagnostics if isinstance(diagnostics, dict) else {}),
                         'evidence_path': str(path), 'gui_action': owner}
    error.add_note(f'GUI 失败现场：{path}')
    return str(path)

"""Video download via the player: stable-size wait and already-downloaded short-circuit."""
import cv2
import numpy as np
import pytest

from backend.core.messaging.wechat_vision import actions
from backend.core.messaging.wechat_vision.context import SceneNotFound


class Clock:
    def __init__(self, on_tick=None):
        self.now, self.on_tick = 0.0, on_tick

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds
        if self.on_tick:
            self.on_tick(self.now)


def test_waits_until_size_stops_growing(tmp_path):
    target = tmp_path / 'v.mp4'
    def grow(now):
        if now <= 2:
            target.write_bytes(b'x' * int(now * 100 + 1))
    clock = Clock(grow)
    assert actions.wait_file_stable(target, timeout=10, settle=1.5, clock=clock, sleep=clock.sleep) == 201
    assert clock.now >= 3.5  # stopped growing at t=2, then held for 1.5s


def test_missing_or_empty_file_times_out(tmp_path):
    clock = Clock()
    with pytest.raises(SceneNotFound):
        actions.wait_file_stable(tmp_path / 'none.mp4', timeout=3, clock=clock, sleep=clock.sleep)
    empty = tmp_path / 'empty.mp4'
    empty.write_bytes(b'')
    with pytest.raises(SceneNotFound):
        actions.wait_file_stable(empty, timeout=3, clock=clock, sleep=clock.sleep)


def test_already_downloaded_original_needs_no_gui(tmp_path):
    thumb = tmp_path / 'a_thumb.jpg'
    cv2.imencode('.jpg', np.zeros((20, 20, 3), np.uint8))[1].tofile(str(thumb))
    original = tmp_path / 'a.mp4'
    original.write_bytes(b'video')
    result = actions.download_video(None, '三机互联', thumb, original)
    assert result == {'already_downloaded': True, 'size': 5, 'path': str(original)}


def test_unreadable_thumbnail_is_rejected(tmp_path):
    with pytest.raises(ValueError):
        actions.download_video(None, '三机互联', tmp_path / 'missing_thumb.jpg', tmp_path / 'a.mp4')

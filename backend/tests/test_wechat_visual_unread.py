import time
from types import SimpleNamespace

import cv2
import numpy as np

from backend.core.messaging.wechat_vision import unread, actions


def scene():
    image = np.full((1151, 958, 3), 240, np.uint8)
    cv2.circle(image, (107, 158), 7, (78, 78, 255), -1)  # service number badge
    cv2.circle(image, (108, 419), 4, (78, 78, 255), -1)  # muted chat dot
    cv2.circle(image, (41, 245), 4, (78, 78, 255), -1)   # discovery dot
    cv2.circle(image, (102, 175), 5, (78, 78, 255), -1)  # red avatar content, not a badge
    lines = [{'text': '懒人信息转发服务', 'x': 115, 'y': 159, 'w': 115, 'h': 17},
             {'text': '未来社微信分部', 'x': 115, 'y': 419, 'w': 103, 'h': 17}]
    frame = SimpleNamespace(image=image, size=(958, 1151), hwnd=1)
    context = SimpleNamespace(main_frame=frame, ocr=lambda *args: lines, windows=SimpleNamespace(account_id='test'),
                              observe=lambda: None, frames=[])
    return context


def test_visual_detection_includes_service_and_muted_badges_but_not_avatar(monkeypatch):
    monkeypatch.setattr(actions, '_check_list_safe', lambda context: None)
    marks = unread.visible_badges(scene(), [
        {'username': 'gh_service', 'name': '懒人信息转发服务'},
        {'username': 'group@chatroom', 'name': '未来社微信分部'}])
    assert [r['username'] for r in marks['rows']] == ['gh_service', 'group@chatroom']
    assert marks['unresolved'] == []
    assert marks['navigation'][0]['name'] == 'discover'


def test_unknown_visible_badge_is_explicitly_unresolved(monkeypatch):
    monkeypatch.setattr(actions, '_check_list_safe', lambda context: None)
    marks = unread.visible_badges(scene(), [])
    assert len(marks['unresolved']) == 2 and marks['rows'] == []


def test_pure_gui_badges_use_visible_rows_without_archive_identities(monkeypatch):
    monkeypatch.setattr(actions, '_check_list_safe', lambda context: None)
    marks = unread.visible_badges(scene(), None)
    assert [r['name'] for r in marks['rows']] == ['懒人信息转发服务', '未来社微信分部']
    assert all(r['username'].startswith('visual:') for r in marks['rows'])
    assert marks['unresolved'] == []


def test_pure_gui_click_requires_badge_to_disappear(monkeypatch):
    monkeypatch.setattr(actions, '_check_list_safe', lambda context: None)
    monkeypatch.setattr(actions, 'leave_moments', lambda context: None)
    monkeypatch.setattr(unread.time, 'sleep', lambda seconds: None)
    ctx = scene()
    ctx.windows.guard_appex = lambda: None
    target = unread.visible_badges(ctx, None)['rows'][0]
    ctx.click_box = lambda frame, box: None
    assert unread.clear_visible_row(ctx, target)['status'] == 'still_unread'
    def click(frame, box):
        assert box[:2] == (115, 159)
        frame.image[150:168, 99:116] = 240
    ctx.click_box = click
    assert unread.clear_visible_row(ctx, target)['status'] == 'cleared'


def test_zero_archive_count_cannot_overrule_a_persistent_visual_badge(monkeypatch):
    ctx = scene()
    monkeypatch.setattr(actions, '_check_list_safe', lambda context: None)
    monkeypatch.setattr(actions, '_scroll_list', lambda *args: None)
    monkeypatch.setattr(actions, 'leave_moments', lambda *args: None)
    monkeypatch.setattr(unread, '_proof_image', lambda context: {'screenshot_path': 'proof.png'})
    monkeypatch.setattr(actions, 'clear_unread', lambda *args, **kwargs: [{'status': 'cleared', 'unread_after': 0}])
    result = unread.sweep_unread(ctx, [
        {'username': 'gh_service', 'name': '懒人信息转发服务'},
        {'username': 'group@chatroom', 'name': '未来社微信分部'}],
        readback=lambda user: 0, max_chats=1, deadline=time.monotonic() + 30)
    assert result['verified'] is False and result['reason'] == 'batch_limit'
    assert result['remaining']


def test_discovery_notice_needs_visual_readback_and_full_scan(monkeypatch):
    ctx = scene()
    ctx.main_frame.image[:, 58:] = 240  # no session badges, only the discovery dot
    monkeypatch.setattr(actions, '_check_list_safe', lambda context: None)
    monkeypatch.setattr(actions, '_scroll_list', lambda *args: None)
    monkeypatch.setattr(actions, 'leave_moments', lambda *args: None)
    monkeypatch.setattr(unread, '_proof_image', lambda context: {'screenshot_path': 'proof.png'})
    calls = []
    def read(context, *, max_pages):
        calls.append(max_pages)
        context.main_frame.image[:, :58] = 240
    monkeypatch.setattr(actions, 'read_moments', read)
    result = unread.sweep_unread(ctx, [], readback=lambda user: 0, max_chats=10, deadline=time.monotonic() + 30)
    assert result['verified'] is True and calls == [0] and result['pages'] >= 4


def test_uncleared_discovery_notice_is_not_success(monkeypatch):
    ctx = scene()
    ctx.main_frame.image[:, 58:] = 240
    monkeypatch.setattr(actions, '_check_list_safe', lambda context: None)
    monkeypatch.setattr(actions, '_scroll_list', lambda *args: None)
    monkeypatch.setattr(actions, 'leave_moments', lambda *args: None)
    monkeypatch.setattr(actions, 'read_moments', lambda *args, **kwargs: None)
    monkeypatch.setattr(unread, '_proof_image', lambda context: {'screenshot_path': 'proof.png'})
    result = unread.sweep_unread(ctx, [], readback=lambda user: 0, max_chats=10, deadline=time.monotonic() + 30)
    assert result['verified'] is False and result['reason'] == 'discovery_notification_not_cleared'

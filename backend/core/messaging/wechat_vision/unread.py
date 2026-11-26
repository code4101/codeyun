"""Visual unread closure: inspect real badges, resolve identities, then prove zero.

Archive counts seed work but cannot prove the UI is clear. Business/service
accounts can live outside ordinary message shards, and notification badges have
no session count at all. Unknown badges block completion instead of disappearing
from a filtered target list.
"""
from __future__ import annotations

import hashlib
import time

import cv2
import numpy as np

from . import actions
from .actions import gui_entry
from .window import STANDARD_LAYOUT


def badge_components(image: np.ndarray) -> dict:
    """Red circles in the aligned avatar-corner/sidebar lanes, excluding content.

    Row association below also requires the circle to sit at the title's top
    edge; red patches within avatars and red text in message previews do not
    count. No OCR of the number is needed, so muted dots and numeric badges use
    the same rule.
    """
    b, g, r = (image[:, :, i].astype(np.int16) for i in range(3))
    red = ((r > 210) & (g < 140) & (b < 160) & (r - g > 80) & (r - b > 60)).astype('uint8')
    result = {'sessions': [], 'navigation': []}
    for kind, left, right, top, bottom in (
            ('sessions', 94, 129, 85, image.shape[0]), ('navigation', 33, 54, 80, 285)):
        mask = red[top:bottom, left:right]
        _, _, stats, centers = cv2.connectedComponentsWithStats(mask)
        for (x, y, w, h, area), center in zip(stats[1:], centers[1:]):
            if not (5 <= w <= 30 and 5 <= h <= 25 and area >= 14):
                continue
            x, y, cx, cy = int(x + left), int(y + top), float(center[0] + left), float(center[1] + top)
            # Two-digit and ellipsis badges extend farther left than a dot.
            if kind == 'sessions' and not ((100 <= x <= 113 or 96 <= x < 100 and w >= 18)
                                           and 102 <= cx <= 117):
                continue
            item = {'box': [x, y, int(w), int(h)], 'center': [cx, cy]}
            if kind == 'navigation':
                nav = min(actions.NAV_Y, key=lambda name: abs(actions.NAV_Y[name] - cy))
                item['name'] = nav if abs(actions.NAV_Y[nav] - cy) <= 20 else 'unknown'
            result[kind].append(item)
    return result


def visible_badges(context, identities: list[dict] | None, *, normal_only: bool = False) -> dict:
    actions._check_list_safe(context)
    frame = context.main_frame
    if abs(frame.size[0] - STANDARD_LAYOUT['client_size'][0]) > 2:
        raise ValueError(f'微信未读检查需要标准列宽，实际 {frame.size}')
    marks = badge_components(frame.image)
    session_marks = marks['sessions']
    if normal_only:
        # Muted sessions use a small dot. Ordinary unread badges are taller,
        # including the overflow pill with an ellipsis instead of a count.
        session_marks = [mark for mark in session_marks if mark['box'][3] >= 11]
    if not session_marks:
        return {'rows': [], 'unresolved': [], 'navigation': marks['navigation']}
    lines = context.ocr(frame, (58, 0, 277, frame.size[1]))
    # OCR can read the digits inside a badge before it reads the chat name.
    # Remove that text before grouping title and preview lines into rows.
    boxes = [mark['box'] for mark in marks['sessions']]
    names = actions.list_name_lines([
        line for line in lines
        if not any(x <= line['x'] and line['x'] + line['w'] <= x + w
                   and y <= line['y'] + line['h'] / 2 <= y + h
                   for x, y, w, h in boxes)
    ])
    rows, unresolved = [], []
    for mark in session_marks:
        anchors = [line for line in names if -10 <= mark['center'][1] - line['y'] <= 2]
        if len(anchors) != 1:
            unresolved.append({**mark, 'reason': 'badge_without_unique_row'})
            continue
        key = actions.list_row_key(anchors[0]['text'])
        if identities is None:
            if normal_only and key in {'折叠的聊天', '公众号'}:
                continue
            # The badge identifies a visible row. Equal truncated titles in
            # different rows are fine because the recheck pins the location too.
            rows.append({'username': 'visual:' + key, 'name': key or anchors[0]['text'], 'kind': 'visible',
                         'visual_row': anchors[0], 'visual_badge': mark, 'unread': 1})
            continue
        matches = [row for row in identities if actions.key_matches(key, row['name']) or
                   (row['username'].endswith('@openim') and key.startswith(actions.list_row_key(row['name']) + '@'))]
        if len(matches) != 1:
            unresolved.append({**mark, 'name': anchors[0]['text'], 'reason': 'row_identity_not_unique'})
            continue
        row = matches[0]
        entry = (row['username'] in {'brandsessionholder', 'brandservicesessionholder', '@placeholder_foldgroup'}
                 or row['username'].startswith('gh_') or row['username'].endswith('@qy_u'))
        rows.append({'username': row['username'], 'name': row['name'],
                     'kind': 'entry' if entry else 'chat', 'unread': row.get('unread_count', 0),
                     **({'back': True} if entry else {}), 'visual_badge': mark})
    return {'rows': rows, 'unresolved': unresolved, 'navigation': marks['navigation']}


@gui_entry
def clear_visible_row(context, target: dict, *, normal_only: bool = False) -> dict:
    """Open exactly the currently observed badged row; prove disappearance in UI."""
    from .window import AppExWindowOpened, appex_windows
    context.observe()
    marks = visible_badges(context, None, normal_only=normal_only)
    target_y = target['visual_badge']['center'][1]
    matches = [row for row in marks['rows'] if row['username'] == target['username']
               and abs(row['visual_badge']['center'][1] - target_y) <= 3]
    if len(matches) != 1:
        return {**target, 'status': 'not_visible'}
    row = matches[0]['visual_row']
    context.click_box(context.main_frame, (row['x'], row['y'], row['w'], row['h']))
    time.sleep(1.2)
    context.observe()
    try:
        context.windows.guard_appex()
    except AppExWindowOpened:
        context.windows.appex_baseline = appex_windows()
    actions.leave_moments(context)
    context.observe()
    after = visible_badges(context, None, normal_only=normal_only)
    remaining = any(abs(r['visual_badge']['center'][1] - target_y) <= 3
                    for r in after['rows'] if r['username'] == target['username'])
    remaining |= any(abs(mark['center'][1] - target_y) <= 3 for mark in after['unresolved'])
    return {**target, 'status': 'still_unread' if remaining else 'cleared',
            'unread_after': int(remaining), 'verification_source': 'screenshot'}


def _proof_image(context) -> dict:
    from backend.core.temp_paths import codeyun_temp_root
    name = str(getattr(context.windows, 'account_id', 'unknown'))
    root = codeyun_temp_root('wechat-unread-verification', name)
    path = root / 'latest.png'  # one bounded current proof per account
    data = cv2.imencode('.png', context.main_frame.image[:, :335])[1].tobytes()
    path.write_bytes(data)
    return {'screenshot_path': str(path), 'screenshot_sha256': hashlib.sha256(data).hexdigest(),
            'screenshot_scope': 'sidebar_and_sessions'}


@gui_entry
def sweep_unread(context, identities: list[dict] | None, *, readback=None, max_chats: int,
                 deadline: float, progress=None, max_pages: int = 80, normal_only: bool = False) -> dict:
    """Sweep all list pages and the discovery notification, then verify at the top.

    Only uniquely resolved rows are opened. A remaining badge, exhausted budget,
    unhandled navigation notice or incomplete list scan is never success.
    New arrivals can create new badges after verified_at; the receipt states the
    exact verification time instead of promising permanent zero unread.
    """
    results, pages, previous, at_bottom = [], 0, None, False
    known = [row['name'] for row in identities or []]
    remaining, reason = [], 'scan_budget_exhausted'
    unresolved = []
    verified = False

    def top():
        nonlocal previous, at_bottom
        actions.leave_moments(context)
        actions._scroll_list(context, -5 if identities is None else -40)
        first = context.main_frame.image[:, 58:335].copy()
        # A bottom-to-top return may need as many wheel steps as the scan.
        # Keep each GUI scroll small and require a stationary frame at the top.
        for _ in range(max_pages if identities is None else 4):
            if time.monotonic() >= deadline:
                return False
            actions._scroll_list(context, -5 if identities is None else -40)
            current = context.main_frame.image[:, 58:335]
            if not actions.frame_moved(first, current):
                previous, at_bottom = None, False
                return True
            first = current.copy()
        return False

    if not top():
        reason = 'list_top_not_verified'
    else:
        while time.monotonic() < deadline and pages < max_pages:
            context.observe()
            marks = visible_badges(context, identities, normal_only=normal_only)
            pages += 1
            if progress:
                progress({'name': f'界面未读检查第 {pages} 屏', 'status': 'checking'})
            remaining = [*unresolved, *marks['rows'], *marks['unresolved']]
            if marks['rows']:
                if len(results) >= max_chats:
                    reason = 'batch_limit'
                    break
                target = marks['rows'][0]
                result = (clear_visible_row(context, target, normal_only=normal_only) if identities is None else
                          actions.clear_unread(context, [target], readback=readback, known=known, max_chats=1)[0])
                results.append(result)
                if progress:
                    progress(result)
                if result['status'] != 'cleared':
                    reason = 'clicked_badge_not_cleared'
                    break
                if not top():
                    reason = 'list_top_not_verified'
                    break
                unresolved.clear()  # The next full scan rechecks every row.
                continue
            image = context.main_frame.image[:, 58:335].copy()
            if previous is not None and not actions.frame_moved(previous, image):
                at_bottom = True
            if not at_bottom:
                unresolved.extend({**mark, 'page': pages} for mark in marks['unresolved'])
                previous = image
                actions._scroll_list(context, 5)
                continue
            if remaining:
                reason = 'unresolved_visual_badge'
                break
            if not normal_only and any(mark['name'] == 'discover' for mark in marks['navigation']):
                actions.read_moments(context, max_pages=0)  # read only, no like/comment/post
                if not top():
                    reason = 'list_top_not_verified'
                    break
                context.observe()
                if any(mark['name'] == 'discover' for mark in visible_badges(context, identities)['navigation']):
                    reason = 'discovery_notification_not_cleared'
                    remaining = [{'navigation': 'discover'}]
                    break
                results.append({'name': '发现/朋友圈', 'kind': 'notification', 'status': 'cleared', 'unread': 1})
                continue
            # A message arriving while we scanned moves to the head of the
            # list. Inspect it again instead of trusting a previous page.
            if not top():
                reason = 'list_top_not_verified'
                break
            context.observe()
            final = visible_badges(context, identities, normal_only=normal_only)
            remaining = [*final['rows'], *final['unresolved'],
                         *[{'navigation': item['name'], **item} for item in final['navigation'] if not normal_only]]
            if remaining:
                reason = 'badge_remains_after_scan'
                if final['rows'] and len(results) < max_chats:
                    continue  # New arrivals during the scan are work, not success.
                break
            verified, reason = True, 'no_normal_unread_badges' if normal_only else 'no_visible_badges'
            break
    return {'verified': verified, 'verified_at': time.time() if verified else None,
            'reason': reason, 'pages': pages, 'results': results, 'remaining': remaining,
            **_proof_image(context)}

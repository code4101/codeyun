"""直连回复的附件：复用旧体系的 CODECLAW_IMAGE:/CODECLAW_FILE: 指令与 send_attachment，以及接收侧的 GUI 兜底。

- 指令须单独一行、写绝对路径；代码块里的不算；重复去重。正文剥掉指令后照常转述/发送。
- 附件在每个聊天自己的附件线程里逐个发送（send_attachment 内部自取 DESKTOP_GUI_RESOURCE 锁，
  这里不取锁）；失败记 failed，不重试，也不重发正文。
- 只读轮次（非 writers 触发、/btw）只能发聊天工作目录内的文件，防止把任意本地文件发出去。
"""
from __future__ import annotations

import logging
from pathlib import Path

from backend.core.messaging.wechat_media_delivery import FILE_MARKER, IMAGE_MARKER, file_path, image_path

logger = logging.getLogger(__name__)
FALLBACK_KINDS = {'file', 'video'}  # vision 不能下载的类型，改用 computer-use 执行器再试一次


def split_attachments(text: str) -> tuple[str, list[dict]]:
    """返回 (剥掉指令行的正文, [{'kind','path','error'}])。路径无效时 error 非空（不抛异常）。"""
    lines, items, seen, fenced = [], [], set(), False
    for line in (text or '').splitlines():
        if line.lstrip().startswith('```'):
            fenced = not fenced
        match, kind = (None, None) if fenced else (IMAGE_MARKER.fullmatch(line), 'image')
        if match is None and not fenced:
            match, kind = FILE_MARKER.fullmatch(line), 'file'
        if not match:
            lines.append(line)
            continue
        raw = match[1].strip()
        if (kind, raw) in seen:
            continue
        seen.add((kind, raw))
        try:
            items.append({'kind': kind, 'path': str((image_path if kind == 'image' else file_path)(raw)), 'error': None})
        except Exception as exc:  # 不存在、过大、不是图片等
            items.append({'kind': kind, 'path': raw, 'error': f'{type(exc).__name__}: {exc}'[:300]})
    return '\n'.join(lines).strip(), items


def guard_paths(items: list[dict], *, cwd: str, writer: bool) -> list[dict]:
    """只读轮次只允许工作目录内的文件。"""
    if writer:
        return items
    root = Path(cwd).resolve()
    guarded = []
    for item in items:
        if item['error'] is None and not Path(item['path']).resolve().is_relative_to(root):
            item = {**item, 'error': '只读轮次只能发送工作目录内的文件'}
        guarded.append(item)
    return guarded


def deliver(store, key: str, chat: dict, items: list[dict], *, turn_id: int | None, attachment_sender=None,
            stop_event=None) -> list[str]:
    """逐个发送附件并记 sends（kind=image/file，text=路径）；返回各自的最终状态。"""
    if attachment_sender is None:
        from backend.core.messaging.wechat_media_delivery import send_attachment as attachment_sender
    statuses = []
    for item in items:
        send_id = store.begin_send(key, item['path'], kind=item['kind'], turn_id=turn_id)
        if item['error']:
            store.finish_send(send_id, 'failed', {'error': item['error']})
            statuses.append('failed')
            continue
        try:
            receipt = attachment_sender(chat['chat_id'], item['path'], sender_account_id=chat['account_id'],
                                        kind=item['kind'], stop_event=stop_event)
        except Exception as exc:
            logger.warning('wechat direct attachment %s failed: %s', item['path'], exc)
            store.finish_send(send_id, 'failed', {'error': f'{type(exc).__name__}: {exc}'[:500]})
            statuses.append('failed')
            continue
        store.finish_send(send_id, 'sent', receipt)
        statuses.append('sent')
    return statuses


def cached_thumbnail(account: str, chat: str, local_id: int, *, storage_factory=None) -> str | None:
    """缓存里可读的缩略图路径（原图拿不到时的兜底）；查不到或出错返回 None，绝不触发 GUI。"""
    try:
        if storage_factory is None:
            from pyxllib.autogui.wechat_accounts import get_account_storage as storage_factory
        resources = storage_factory(account).message_resources(chat, int(local_id))
        for item in (resources or {}).get('items', []):
            export = item.get('export') or {}
            if export.get('readable') and export.get('variant') == 'thumbnail' and export.get('stored_path'):
                return str(export['stored_path'])
    except Exception as exc:
        logger.info('wechat direct thumbnail lookup failed: %s', exc)
    return None


def direct_attachment_reader(account: str, chat: str, local_id: int, *, acquire=None, thumbnail=cached_thumbnail) -> dict:
    """直连专用的附件读取：先用默认 vision；文件/视频仍未取得时改用 computer-use 再试一次。
    最终仍失败时附上缓存缩略图路径（thumbnail），供图片按「只有缩略图」提交。"""
    if acquire is None:
        from backend.core.messaging.wechat_content import acquire_attachments as acquire
    result = acquire(account, chat, local_id)
    pending_kinds = {item.get('kind') for item in result.get('pending') or []}
    vision_unsupported = 'SceneNotFound' in str(result.get('error') or '')
    if result.get('status') == 'failed' and (pending_kinds & FALLBACK_KINDS or vision_unsupported):
        second = acquire(account, chat, local_id, executor='computer-use')
        result = second if second.get('status') == 'loaded' or second.get('files') else {**second, 'vision': result}
    if result.get('status') == 'failed' and not result.get('files'):
        thumb = thumbnail(account, chat, local_id)
        if thumb:
            result = {**result, 'thumbnail': thumb}
    return result

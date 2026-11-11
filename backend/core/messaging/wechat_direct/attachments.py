"""直连回复的附件：复用旧体系的 CODECLAW_IMAGE:/CODECLAW_FILE: 指令与 send_attachment，以及接收侧的 GUI 兜底。

- 指令须单独一行、写绝对路径；代码块里的不算；重复去重。正文剥掉指令后照常转述/发送。
- 附件在每个聊天自己的附件线程里逐个发送（send_attachment 内部自取 DESKTOP_GUI_RESOURCE 锁，
  这里不取锁）；只有提供方确认未提交才有限重试，不重发正文。
- 只读轮次（非 writers 触发、/btw）只能发聊天工作目录内的文件，防止把任意本地文件发出去。
"""
from __future__ import annotations

import hashlib
import logging
from pathlib import Path

from backend.core.messaging.wechat_media_delivery import FILE_MARKER, IMAGE_MARKER, file_path, image_path

logger = logging.getLogger(__name__)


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


RETRY_DELAY_SECONDS = 30
MAX_RETRIES = 3  # 「确定没发出」最多再试 3 次，即每个附件最多共 4 次尝试
OWNER_RETRY_NOTE = '失败的已按规则自动重试，仍未发出（或无法确认）的需要人工补发'
READBACK_WAIT_SECONDS = 30


def failure_reason(exc: BaseException | None, *, uncertain: bool = False) -> str:
    """失败原因的一句大白话。"""
    if uncertain:
        return '没能确认是否已发出，为避免重复没有重发'
    text = f'{type(exc).__name__}: {exc}' if exc is not None else ''
    rules = [('resource_busy', '桌面正被其他任务占用'), ('草稿', '微信输入框里有未发送的草稿'),
             ('唯一可核验的聊天', '找不到要发送的聊天'), ('名称重复', '有同名聊天，无法确定发给谁'),
             ('窗口', '微信窗口没有找到或状态异常'), ('lease', '桌面占用权限已失效'),
             ('绝对路径', '文件路径无效'), ('MiB', '文件不存在或太大'), ('FileNotFound', '文件不存在'),
             ('SceneNotFound', '微信界面没有按预期响应'), ('Timeout', '微信界面没有按预期响应')]
    return next((reason for needle, reason in rules if needle in text), '发送出错')


def file_digest(path: Path) -> tuple[int, str]:
    """Hash a delivery original with bounded memory, counting the bytes read.

    Counting the same stream avoids pairing a pre-read stat size with a newer
    file's digest. Multiple chats may verify large files concurrently.
    """
    size, digest = 0, hashlib.md5()
    with Path(path).open('rb') as stream:
        while chunk := stream.read(1024 * 1024):
            size += len(chunk)
            digest.update(chunk)
    return size, digest.hexdigest()


def file_echo_matches(text: str, *, name: str, size: int, md5: str) -> bool:
    """Match a native file card, decoding XML entities/CDATA before comparing.

    An absent digest may use name/size evidence; a present invalid or different
    digest must never be treated as absent.
    """
    from xml.etree import ElementTree as ET
    try:
        root = ET.fromstring(text)
        app = root if root.tag == 'appmsg' else root.find('./appmsg')
        if app is None or (app.findtext('type') or '').strip() != '6':
            return False
        actual_size = int((app.findtext('./appattach/totallen') or '').strip())
        digests = [(node.text or '').strip() for node in [*app.findall('md5'), *app.findall('./appattach/md5')]]
        return (app.findtext('title') == name and actual_size == size
                and all(not value or value.lower() == md5.lower() for value in digests))
    except (ET.ParseError, ValueError):
        return False


def image_echo_matches(text: str, *, md5: str) -> bool:
    """Only the original image's md5 attribute proves delivery, never thumb MD5."""
    from xml.etree import ElementTree as ET
    try:
        root = ET.fromstring(text)
        node = root if root.tag == 'img' else root.find('./img')
        return node is not None and (node.get('md5') or '').strip().lower() == md5.lower()
    except ET.ParseError:
        return False


def echo_verdict(chat: dict, item: dict, since: float, *, storage_factory=None) -> str | None:
    """回读核对：'sent' 已发出、'absent' 确认没发出、None 拿不到结果。

    用 send_attachment 同款公共接口：机器人账号在 since 之后发到该聊天的消息；
    图片按回显 md5（与本地原图 md5 一致），文件按 <title> 文件名 + <totallen> 字节数（有 <md5> 就比）；
    都不中时再用 same_image/same_file 比对可读原件。
    """
    from backend.core.messaging.wechat_media_delivery import same_file, same_image, sticker_message_md5
    try:
        if storage_factory is None:
            from pyxllib.autogui.wechat_accounts import get_account_storage as storage_factory
        storage = storage_factory(chat['account_id'])
        storage.poll_updates()
        rows = storage.list_messages(chat['chat_id'], limit=30, include_resources=False)['items']
        path = Path(item['path'])
        if item['kind'] == 'image':  # 超大图实际发的是缩小副本
            from backend.core.messaging.wechat_media_delivery import sendable_image
            path = sendable_image(path)
        size, md5 = file_digest(path)
        mine = [r for r in rows if r.get('sender_username') == chat['account_id']
                and float(r.get('create_time') or 0) >= since - 2]
        for row in mine:
            text = str(row.get('message_text') or row.get('text') or '')
            # 微信可把同一 GIF 归档为表情(type47)或 appmsg/type8，而非普通图片/文件。
            if path.suffix.lower() == '.gif' and sticker_message_md5(row) == md5:
                return 'sent'
            if item['kind'] == 'image' and row.get('local_type_normalized') == 3:
                # 实测：回显 img 的 md5 与本地原图一致；length 不等于原图字节数，不能用来判断
                if image_echo_matches(text, md5=md5):
                    return 'sent'
            if item['kind'] == 'file' and file_echo_matches(text, name=path.name, size=size, md5=md5):
                return 'sent'
            resources = storage.message_resources(chat['chat_id'], row['local_id'])
            for export in [i.get('export') or {} for i in resources.get('items', [])]:
                if not export.get('readable') or not export.get('stored_path'):
                    continue
                actual = Path(export['stored_path'])
                if (item['kind'] == 'image' and export.get('kind') == 'image' and same_image(path, actual)) or \
                        (item['kind'] == 'file' and same_file(path, actual)):
                    return 'sent'
        return 'absent'
    except Exception as exc:
        logger.warning('wechat direct attachment readback failed: %s', exc)
        return None


def _wait(stop_event, seconds: float) -> bool:
    """等待；被 stop 打断返回 True。"""
    if stop_event is None:
        import time
        time.sleep(seconds)
        return False
    return stop_event.wait(seconds)


def send_one(chat: dict, item: dict, *, attachment_sender, verify, stop_event, wait=_wait,
             retry_delay: float = RETRY_DELAY_SECONDS, max_retries: int = MAX_RETRIES,
             readback_wait: float = READBACK_WAIT_SECONDS, clock=None) -> dict:
    """发一个附件，绝不重复发送：确定没发出才重试；不确定先回读，判断不了就不再发。"""
    import time
    clock = clock or time.time
    attempts, retries = [], 0
    while True:
        if stop_event is not None and stop_event.is_set():
            return {'status': 'failed', 'cancelled': True, 'committed': False,
                    'reason': '发送已取消，未提交附件', 'attempts': attempts}
        since = clock()
        try:
            receipt = attachment_sender(chat['chat_id'], item['path'], sender_account_id=chat['account_id'],
                                        kind=item['kind'], stop_event=stop_event)
            from backend.core.messaging.wechat_delivery_receipts import reject_negative_receipt
            reject_negative_receipt(receipt)
            attempts.append({'result': 'sent'})
            return {'status': 'sent', 'receipt': receipt, 'attempts': attempts}
        except Exception as exc:
            committed = getattr(exc, 'committed', None)
            entry = {'error': f'{type(exc).__name__}: {exc}'[:300], 'committed': committed}
            if isinstance(getattr(exc, 'receipt', None), dict):
                entry['receipt'] = exc.receipt
            if isinstance(getattr(exc, 'diagnostics', None), dict):
                entry['diagnostics'] = exc.diagnostics
            attempts.append(entry)
            if committed is not False:  # 已提交或无法判断：一律先回读
                def readback():
                    # A custom/provider reader can itself fail. Missing evidence
                    # never proves non-delivery or invalidates other batch items.
                    try:
                        return verify(chat, item, since)
                    except Exception as read_error:
                        entry.setdefault('readback_errors', []).append(
                            f'{type(read_error).__name__}: {read_error}'[:300])
                        logger.warning('wechat attachment readback raised: %s', read_error)
                        return None
                verdict = readback()
                if verdict != 'sent':
                    if wait(stop_event, readback_wait):
                        verdict = None
                    else:
                        second = readback()
                        verdict = second if second == 'sent' or (verdict == 'absent' and second == 'absent') else None
                entry['readback'] = verdict
                if verdict == 'sent':
                    return {'status': 'sent', 'receipt': {'readback': 'confirmed'}, 'attempts': attempts}
                # 没查到是观测缺失，不能推翻“发送已提交”。只有提供方明确 committed=False 才可重试。
                return {'status': 'uncertain', 'reason': failure_reason(exc, uncertain=True), 'attempts': attempts}
            if retries >= max_retries or wait(stop_event, retry_delay):
                return {'status': 'failed', 'reason': failure_reason(exc), 'attempts': attempts}
            retries += 1


def failure_notice(failures: list[tuple[dict, str, str]]) -> str:
    """合并通知，准确区分未送达与送达未确认。"""
    parts = [f"{'图片' if item['kind'] == 'image' else '文件'} {Path(item['path']).name} "
             f"{'送达未确认' if status == 'uncertain' else '没发出去'}：{reason}"
             for item, reason, status in failures]
    return '；'.join(parts)


def is_group_chat(chat_id) -> bool:
    return str(chat_id or '').endswith('@chatroom')


def owner_notice(group: str, notice: str, *, retry: str) -> str:
    """业务群里不发内部失败提示，改发给所有者私聊：写明群名、文件、原因和是否需要人工处理。"""
    return f'群「{group}」有附件交付异常（群里未提示）：{notice}。{retry}'


def deliver(store, key: str, chat: dict, items: list[dict], *, turn_id: int | None, attachment_sender=None,
            stop_event=None, verify=None, notify=None, wait=_wait, retry_delay: float = RETRY_DELAY_SECONDS,
            max_retries: int = MAX_RETRIES, readback_wait: float = READBACK_WAIT_SECONDS,
            send_ids: list[int] | None = None) -> list[str]:
    """逐个发送附件并记 sends（kind=image/file，text=路径）；返回各自的最终状态（sent/failed/uncertain）。

    全部尝试后仍有失败的，合并成一句通过 notify(text) 发一次（每轮最多一次）。
    """
    if attachment_sender is None:
        from backend.core.messaging.wechat_media_delivery import send_attachment as attachment_sender
    verify = verify or echo_verdict
    if send_ids is not None and len(send_ids) != len(items):
        raise ValueError('附件发送记录数量与附件不一致')
    statuses, failures = [], []
    for index, item in enumerate(items):
        send_id = send_ids[index] if send_ids is not None else store.begin_send(key, item['path'], kind=item['kind'], turn_id=turn_id)
        if item['error']:  # 校验失败：重试也不会好，直接按最终失败
            store.finish_send(send_id, 'failed', {'error': item['error']})
            statuses.append('failed')
            failures.append((item, failure_reason(ValueError(item['error'])), 'failed'))
            continue
        outcome = send_one(chat, item, attachment_sender=attachment_sender, verify=verify, stop_event=stop_event,
                           wait=wait, retry_delay=retry_delay, max_retries=max_retries, readback_wait=readback_wait)
        store.finish_send(send_id, outcome['status'], outcome)
        statuses.append(outcome['status'])
        if outcome['status'] != 'sent':
            logger.warning('wechat direct attachment %s %s: %s', item['path'], outcome['status'], outcome.get('reason'))
            failures.append((item, outcome['reason'], outcome['status']))
    if failures and notify and not (stop_event is not None and stop_event.is_set()):
        notify(failure_notice(failures))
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


def direct_attachment_reader(account: str, chat: str, local_id: int, *, acquire=None, thumbnail=cached_thumbnail,
                             stop_event=None) -> dict:
    """提供方执行确定性原件下载；直连层只补充缓存缩略图，不启动 AI GUI。"""
    if acquire is None:
        from backend.core.messaging.wechat_content import acquire_attachments as acquire
    result = acquire(account, chat, local_id, **({'stop_event': stop_event} if stop_event is not None else {}))
    if result.get('status') == 'failed' and not result.get('files'):
        thumb = thumbnail(account, chat, local_id)
        if thumb:
            result = {**result, 'thumbnail': thumb}
    return result

"""Reply formatting and durable delivery, independent of task/model orchestration.

Every visible text segment is bounded, including its quote and numbering.
All references and attachments are validated before the first side effect.
Uncertain delivery is frozen for reconciliation, never retried by this layer.
"""
from __future__ import annotations

from dataclasses import dataclass
from dataclasses import field
from pathlib import Path

from backend.core.messaging.wechat_media_delivery import reply_attachments, send_image, send_file
from backend.core.messaging.wechat_reply_groups import reply_groups, quoted_group_text
from backend.core.messaging.wechat_delivery_receipts import reject_negative_receipt

DEFAULT_REPLY_LIMIT = 800


def split_wechat_text(text: str, limit: int = DEFAULT_REPLY_LIMIT) -> list[str]:
    """Lossless paragraph-aware splitting; length includes every visible character."""
    if type(limit) is not int or limit < 40:
        raise ValueError('reply length limit must be an integer >=40')
    parts = []
    while len(text) > limit:
        end = text.rfind('\n', 0, limit+1)
        if end < limit//2:
            end = limit
        parts.append(text[:end])
        text = text[end:]
    if text:
        parts.append(text)
    return parts


@dataclass
class ReplyPlan:
    groups: list[dict]
    parts: list[tuple[str, str]]
    question_seqs: set[int]
    operational_notes: list[dict] = field(default_factory=list)


def prepare_reply(text: str, sources: list[dict], *, private: bool, limit: int = DEFAULT_REPLY_LIMIT) -> ReplyPlan:
    if type(limit) is not int or not 100 <= limit <= DEFAULT_REPLY_LIMIT:
        raise ValueError('reply_max_chars must be an integer 100..800')
    from backend.core.messaging.wechat_reply_policy import extract_operational_notes
    text, notes = extract_operational_notes(text)
    if notes and not text:
        raise ValueError('Operational notes alone are not a user reply')
    groups = reply_groups(text, sources) if private else [{'text':text, 'question_seqs':[]}]
    manifest, parts = [], []
    for group in groups:
        body, attachments = reply_attachments(group['text'])
        body = quoted_group_text(group, body)
        manifest.append({**{k:v for k,v in group.items() if k!='text'}, 'text':body})
        parts.extend(('text', part) for part in split_wechat_text(body, limit))
        parts.extend(attachments)
    return ReplyPlan(manifest, parts, {seq for group in groups for seq in group.get('question_seqs', [])}, notes)


def quote_first_line(plan: ReplyPlan) -> ReplyPlan:
    """A native card supplies the source; quote the answer's first line, without a duplicate textual source header."""
    if len(plan.groups) == 1 and plan.groups[0].get('quote_text') and plan.parts and plan.parts[0][0] == 'text':
        prefix = f"回复「{plan.groups[0]['quote_text']}」\n\n"
        if plan.parts[0][1].startswith(prefix):
            plan.parts[0] = ('text', plan.parts[0][1][len(prefix):])
            plan.groups[0]['text'] = plan.groups[0]['text'].removeprefix(prefix)
            plan.groups[0]['quote_mode'] = 'native'
    if plan.parts and plan.parts[0][0] == 'text' and '\n' in plan.parts[0][1].strip():
        head, rest = plan.parts[0][1].strip().split('\n', 1)
        plan.parts[0:1] = [('text', head)] + ([('text', rest)] if rest.strip() else [])
    return plan


def deliver_reply(store, hook: dict, through: int, text: str, plan: ReplyPlan, **kwargs) -> str:
    """Serialize ordinary replies and mirrored results for one recipient."""
    from backend.core.messaging.wechat_direct.control import chat_resource
    from backend.core.runtime.resource_leases import hold_resource
    from backend.core.messaging.wechat_reply_policy import extract_operational_notes
    # Delivery receipts must also stay clean, or a later recovery prompt would
    # reintroduce an internal note as if it had been sent to the user.
    text, _ = extract_operational_notes(text)
    with hold_resource(chat_resource('delivery', hook), 'wechat-result-delivery',
                       wait_seconds=15, stop_event=kwargs.get('stop_event')) as lease:
        return _deliver_reply(store, hook, through, text, plan, lease=lease, **kwargs)


def _deliver_reply(store, hook: dict, through: int, text: str, plan: ReplyPlan, *, lease,
                  sender=None, image_sender=None, file_sender=None, stop_event=None,
                  notification_id: int | None = None, independent_seq: int | None = None,
                  independent_reviewed_through: int | None = None,
                  task_id: str | None = None,
                  task_reviewed_seqs: list[int] | None = None,
                  dot_request_id: str | None = None,
                  attachment_retry_delay: float | None = None,
                  quote_local_id: int | None = None, quote_sender=None, quote_required: bool = False) -> str:
    """Return sent/uncertain/stale; partial groups retain every omitted question.

    With ``quote_sender`` and ``quote_local_id`` the first text part goes through
    ``quote_sender`` (``None`` = not needed, send normally). A quote that
    definitely did not leave (``committed is False``) falls back to the normal
    send; anything possibly sent freezes the reply as uncertain. With
    ``quote_required`` (a user-requested quote) no failure falls back: the
    reply freezes and the receipt keeps the exception's real ``committed``.
    """
    key = hook['key']
    identity = max(plan.question_seqs) if plan.question_seqs else through
    from threading import Event
    from backend.core.messaging.wechat_vision.operation import OperationSignal
    stop_event = OperationSignal(stop_event or Event(), lease.check)
    with lease.fence():
        reply_id = (store.reserve_task_reply(key, task_id, sorted(plan.question_seqs), text,
                                        reviewed_seqs=task_reviewed_seqs) if task_id is not None
                else store.reserve_dot_reply(key, dot_request_id, sorted(plan.question_seqs), through, text)
                if dot_request_id is not None else store.reserve_independent_reply(key, independent_seq, text,
                    reviewed_through=independent_reviewed_through if independent_reviewed_through is not None else through) if independent_seq is not None
                else store.reserve_codex_notification(notification_id) if notification_id is not None
                else store.reserve_reply(key, identity, text, reviewed_through=through))
    if reply_id is None:
        if notification_id is not None or independent_seq is not None or dot_request_id is not None or task_id is not None:
            return 'stale'
        if store.pending_messages(key, through):
            return 'stale'
        raise RuntimeError('Reply already reserved; delivery must be reconciled')
    try:
        with lease.fence():
            for note in plan.operational_notes:
                store.record_operational_notice(key, **note)
            store.set_meta(f'reply_groups:{reply_id}', plan.groups)
        if sender is None:
            from pyxllib.autogui.weixin4_instrumentation import send_text
            sender = send_text
        receipts = []
        for index, (kind, part) in enumerate(plan.parts):
            with lease.fence():
                store.set_meta(f'reply_parts:{reply_id}', {'sent':len(receipts), 'total':len(plan.parts), 'sending':index})
            if kind == 'text':
                result = None
                if quote_sender is not None and quote_local_id is not None and not receipts:
                    result = send_quoted_part(quote_sender, hook, quote_local_id, part, stop_event, quote_required)
                if result is None:
                    lease.check()
                    result = sender(hook['chat_id'], part, sender_account_id=hook['account_id'])
            else:
                try:
                    result = _send_attachment_part((image_sender or send_image) if kind == 'image' else (file_sender or send_file),
                                                   hook, part, stop_event, attachment_retry_delay)
                except Exception as exc:
                    if getattr(exc, 'committed', None) is not False:
                        raise
                    # 确定没发出：重试用尽也不冻结会话，提示一声后继续发后面的部分
                    lease.check()
                    result = _unsent_attachment_notice(sender, hook, kind, part, exc)
            reject_negative_receipt(result)
            receipts.append(result)
            with lease.fence():
                store.set_meta(f'reply_parts:{reply_id}', {'sent':len(receipts), 'total':len(plan.parts), 'sending':None})
            lease.progress()
        with lease.fence():
            store.finish_reply(reply_id, 'sent', receipts[0] if len(receipts)==1 else {'parts':receipts})
        return 'sent'
    except Exception as exc:
        with lease.fence():
            store.finish_reply(reply_id, 'uncertain', {'error':str(exc), 'committed':getattr(exc, 'committed', None)})
        return 'uncertain'


def _unsent_attachment_notice(sender, hook: dict, kind: str, part: str, exc: Exception) -> dict:
    """所有者私聊照常就地提示；业务群里不发内部失败提示，改发所有者私聊，提示失败只记日志不冻结。"""
    import logging
    from backend.core.messaging.wechat_direct.attachments import MAX_RETRIES, failure_reason, owner_notice
    notice = f"{'图片' if kind == 'image' else '文件'} {Path(str(part)).name} 没发出去：{failure_reason(exc)}"
    result = {'failed': str(part), 'error': f'{type(exc).__name__}: {exc}'[:300], 'notice': notice}
    logger = logging.getLogger(__name__)
    logger.warning('wechat attachment unsent hook=%s path=%s: %s', hook['key'], part, result['error'])
    if hook.get('kind') == 'owner_private':
        result['notice_receipt'] = sender(hook['chat_id'], notice, sender_account_id=hook['account_id'])
        return result
    from backend.core.messaging.wechat_agent import OWNER_ACCOUNT
    text = owner_notice(hook.get('name') or hook['chat_id'], notice,
                        retry=f'已自动重试 {MAX_RETRIES} 次仍未发出，需要人工补发')
    result.update(notice=text, notice_to='owner-private')
    try:
        result['notice_receipt'] = sender(OWNER_ACCOUNT, text, sender_account_id=hook['account_id'])
    except Exception as notice_exc:
        logger.warning('owner notice for unsent attachment failed: %s', notice_exc)
        result['notice_error'] = f'{type(notice_exc).__name__}: {notice_exc}'[:300]
    return result


def send_quoted_part(quote_sender, hook: dict, local_id: int, part: str, stop_event, required: bool = False) -> dict | None:
    try:
        return reject_negative_receipt(quote_sender(hook['chat_id'], local_id, part, sender_account_id=hook['account_id'], stop_event=stop_event))
    except Exception as exc:
        if required or getattr(exc, 'quote_draft_pending', False) or getattr(exc, 'committed', None) is not False:
            raise
        import logging
        logging.getLogger(__name__).warning('引用回复未发出，改普通发送：%s: %s', type(exc).__name__, exc)
        return None


def _send_attachment_part(send, hook: dict, path: str, stop_event, retry_delay: float | None):
    """An attachment that definitely did not leave (``committed is False``) is retried
    under the direct-reply rule; anything possibly sent propagates and freezes the reply."""
    import threading
    from backend.core.messaging.wechat_direct.attachments import MAX_RETRIES, RETRY_DELAY_SECONDS
    stop = stop_event or threading.Event()
    for attempt in range(MAX_RETRIES + 1):
        if stop.is_set():
            raise InterruptedError('微信附件发送已取消')
        try:
            return reject_negative_receipt(send(hook['chat_id'], path, sender_account_id=hook['account_id'], stop_event=stop_event))
        except Exception as exc:
            if (getattr(exc, 'committed', None) is not False or attempt == MAX_RETRIES
                    or stop.wait(RETRY_DELAY_SECONDS if retry_delay is None else retry_delay)):
                raise

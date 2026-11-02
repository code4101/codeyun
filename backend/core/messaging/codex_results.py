"""Thread-scoped result subscriptions; only the engineering worker sends.

Native hooks may submit completion payloads to record_codex_turn_result. The
worker also reads the provider's durable completion events so already-open
desktop threads need no restart or global notify replacement. Both paths share
the native (thread_id, turn_id) deduplication key and persisted outbox.
"""
from __future__ import annotations

import time
import re
import math

from backend.core.codex.sessions import (
    CodexCacheRefreshBusyError, CodexCacheSourceChangedError, read_codex_completed_turns,
)
from backend.core.messaging.wechat_agent_store import AgentStore
from backend.core.messaging.wechat_delivery import prepare_reply, deliver_reply


def result_store():
    from backend.core.messaging.wechat_agent import agent_root
    return AgentStore(agent_root() / 'events.sqlite')


def configure_codex_reporting(thread_id: str, *, mode: str, store=None):
    """Choose stages_only for incremental research reports, or turns_and_stages.

    In stages_only the agent must explicitly submit each new completed receipt
    through record_codex_stage_result, including material failures/decisions.
    Native final summaries and waiting turns remain in the original session.
    No message is sent and no game/Goal/scheduler state is changed.
    """
    return (store or result_store()).configure_codex_reporting(thread_id, mode=mode)


def record_codex_stage_result(thread_id: str, stage_id: str, text: str, *, store=None, question_seqs=()):
    """Queue an explicitly completed business stage without waiting for Stop.

    The owning agent calls after reading the real completion receipt. stage_id
    identifies a business milestone within its instance/cycle, not a poll or
    repeated verification attempt. Report only new results, material failures
    or required decisions; do not append standing future-validation lists. The existing
    subscription fixes the destination; retries never duplicate a stage.
    This records only: engineering retains all sending and readback ownership.
    """
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}', stage_id):
        raise ValueError('Stable business stage ID required')
    if not text.strip():
        raise ValueError('Business stage result required')
    # Compatibility with existing owner-acknowledgement stage keys. These are
    # question answers, not fresh business receipts, and use the shared ledger.
    owner_source = re.search(r'(?:^|-)owner(\d+)(?:-|$)', stage_id)
    if owner_source and not question_seqs:
        question_seqs = (int(owner_source[1]),)
    return record_codex_turn_result({'thread_id': thread_id,
        'turn_id': 'stage:' + stage_id, 'text': text, 'question_seqs': list(question_seqs)}, store=store)


def format_fanxiu_amount(value: int) -> str:
    """Display resource amounts with four significant digits and 万/亿 units."""
    if type(value) is not int or value < 0:
        raise ValueError('Nonnegative integer amount required')
    scale, unit = (100000000, '亿') if value >= 100000000 else ((10000, '万') if value >= 10000 else (1, ''))
    number = value / scale
    decimals = max(0, 3 - math.floor(math.log10(number))) if number else 0
    return f'{number:.{decimals}f}{unit}'


def format_xutian_batch_progress(*, requested: int, completed: int, currency_delta: int,
                                current_currency: int, next_tier_total: int | None,
                                finite_total: int, next_tier_name: str | None = None) -> str:
    """Compact business receipt; tier totals come from the current shop plan.

    None means every finite milestone is funded, not missing evidence. Callers
    must refresh the next tier after settlement and never substitute old targets.
    The engineering notification adds the shared heading.
    """
    numbers = (requested, completed, currency_delta, current_currency, finite_total)
    if any(type(value) is not int or value < 0 for value in numbers):
        raise ValueError('Progress requires nonnegative integer receipt values')
    if next_tier_total is not None and (type(next_tier_total) is not int or next_tier_total <= 0):
        raise ValueError('Next tier requires a positive total or completed None')
    if next_tier_total is not None and next_tier_total <= current_currency:
        raise ValueError('下一档已被当前余额满足；请用结算后钱包重算，不使用旧投影余额')
    if next_tier_total is not None and (not isinstance(next_tier_name, str) or not next_tier_name.strip()):
        raise ValueError('进度报告必须提供当前目标档次的真实商品名称')
    next_text = (next_tier_name.strip() + format_fanxiu_amount(next_tier_total)
                 if next_tier_total is not None else '已达全部档')
    return (f'虚天请求{requested}次，纳元晶+{format_fanxiu_amount(currency_delta)}，'
            f'当前{format_fanxiu_amount(current_currency)}/{next_text}/总需{format_fanxiu_amount(finite_total)}。')


def subscribe_codex_results(thread_id: str, account_id: str, chat_id: str, *, enabled=True, include_latest=False,
                            allow_images=False):
    """Bind an existing owner's engineering group; never replay older history.

    Repeated enable calls preserve already queued/sent results. include_latest
    is an explicit initial synchronization, not a send probe or test message.
    """
    from backend.core.messaging.wechat_agent import OWNER_ACCOUNT
    from backend.core.messaging.wechat_direct.config import load_config
    hooks = [h for h in load_config()['chats'] if h['account_id'] == account_id
             and h['chat_id'] == chat_id and h['kind'] == 'group'
             and h['domain'] == 'fanxiu' and OWNER_ACCOUNT in h['writers']]
    if len(hooks) != 1:
        raise ValueError('Explicit owner-enabled fanxiu destination required')
    is_claude = thread_id.startswith('claude:')
    turns = [] if is_claude else read_codex_completed_turns(thread_id)
    store = result_store()
    key = hooks[0].get('source_key') or hooks[0]['key']
    store.ensure_hook(key, account_id, chat_id)
    store.set_meta('codex_result_images:' + thread_id, bool(allow_images))
    store.subscribe_codex_thread(thread_id, key, turns[:-1] if include_latest else turns, enabled=enabled)
    if is_claude:
        store.configure_codex_reporting(thread_id, mode='stages_only')
    if enabled and include_latest and turns:
        record_codex_turn_result(turns[-1], store=store)
    return store.codex_notifications_status()


def record_codex_turn_result(payload: dict, *, store=None):
    """Accept native Stop/notify/provider payloads; routing comes from subscription.

    A Stop event with stop_hook_active may be continued again. Ignore that
    intermediate Stop and let the durable task_complete event establish finality.
    """
    if payload.get('stop_hook_active'):
        return False
    thread = payload.get('thread_id') or payload.get('session_id') or payload.get('thread-id')
    turn = payload.get('turn_id') or payload.get('turn-id')
    text = payload.get('text') or payload.get('last_assistant_message') or payload.get('last-assistant-message')
    if not all(isinstance(v, str) and v.strip() for v in (thread, turn, text)):
        raise ValueError('Completion requires thread ID, native turn ID and final text')
    store = store or result_store()
    # Owner-authorized question screenshots live in one dedicated evidence
    # directory. General files and unrelated local images remain text only.
    text = text.replace('CODECLAW_FILE:', '文件路径：')
    if not store.get_meta('codex_result_images:' + thread, False):
        text = text.replace('CODECLAW_IMAGE:', '图片路径：')
    else:
        from backend.core.messaging.wechat_media_delivery import IMAGE_MARKER, image_path
        from backend.core.temp_paths import codeyun_temp_root
        allowed = codeyun_temp_root('fanxiu-question-evidence').resolve()
        for line in text.splitlines():
            match = IMAGE_MARKER.fullmatch(line)
            if match and not image_path(match[1]).is_relative_to(allowed):
                raise ValueError('咨询截图须放在 fanxiu-question-evidence 临时目录')
    return store.enqueue_codex_completion(thread, turn, '【凡修进度同步】\n' + text,
                                          question_seqs=payload.get('question_seqs', ()))


def read_codex_notification_archive(notification: dict, *, hook: dict, source,
                                    reply_max_chars: int = 800) -> dict:
    """Read bounded matching archives for an already-sent notification.

    No send, poll/refresh, or receipt mutation occurs. Search candidates are
    checked against decoded text, sender and time. Some archive providers search
    raw (possibly compressed) content, so a missing match also checks at most
    100 recent decoded messages, shared by all parts. Older absent echoes remain
    unproven; an absent echo never authorizes replay.
    """
    if notification.get('status') != 'sent':
        raise ValueError('Archive verification requires a sent notification')
    parts = prepare_reply(notification['text'], [], private=False, limit=reply_max_chars).parts
    echoes = []
    recent_rows = None
    for kind, part in parts:
        if kind != 'text':
            continue
        page = source.list_messages(hook['chat_id'], q=part, limit=100, include_resources=False)
        def matching_echo(rows):
            return next((row for row in rows
                if row.get('sender_username') == hook['account_id']
                and row.get('create_time', 0) >= notification['created_at'] - 3
                and part in row.get('message_text', '')), None)

        echo = matching_echo(page['items'])
        if echo is None:
            if recent_rows is None:
                recent_rows = source.list_messages(
                    hook['chat_id'], limit=100, include_resources=False)['items']
            echo = matching_echo(recent_rows)
        echoes.append(echo)
    verified = bool(echoes) and all(echoes)
    return {'status': 'verified' if verified else 'awaiting_archive',
            'checked_at': time.time(), 'local_ids': [row['local_id'] for row in echoes if row]}


def sync_codex_results(service):
    """Engineering-only sweep: collect completions, refresh inbox, deliver receipts.

    It never resumes Codex or changes game execution. Failed discovery preserves
    pending notifications. Every ordinary discovery failure defers only that
    subscription while independent discovery, delivery and archive reads continue.
    Interrupt/exit exceptions propagate; failed/ambiguous delivery remains frozen.
    """
    store = service.store
    state = store.codex_notifications_status()
    deferred = []
    archive_errors = []

    def worker_health():
        import os
        return {"checked_at": time.time(),
                "worker_pid": os.getpid(),
                "archive_verification_contract": "bounded_horizon_literal_full_text_v3",
                "completion_discovery_contract": "native_completion_only_v2",
                "discovery_failure_isolation_contract": "per_subscription_exception_v1",
                "error": ("Completion discovery deferred: " + "; ".join(
                    item["thread_id"] + ": " + item["code"] for item in deferred)) if deferred else (
                    f"Archive verification deferred for {len(archive_errors)} notifications" if archive_errors else None),
                "deferred_subscriptions": deferred.copy(),
                "archive_verification_errors": archive_errors.copy()}

    for subscription in state['subscriptions']:
        if subscription['enabled']:
            # Explicit stages are already durably queued. Native summaries
            # are disabled in this mode, so reading an ever-growing rollout
            # only delays delivery of the accepted stage receipts.
            policy = store.get_meta('codex_reporting:' + subscription['thread_id']) or {}
            if policy.get('mode') == 'stages_only':
                continue
            thread_id = subscription['thread_id']
            marker = 'codex_result_discovery:' + thread_id
            phase = 'read_native_completions'
            try:
                turns = read_codex_completed_turns(thread_id)
                phase = 'record_native_completions'
                for turn in turns:
                    record_codex_turn_result(turn, store=store)
            except Exception as exc:
                # No empty completion substitute or consumption update. The next
                # normal sweep retries discovery; durable outbox delivery proceeds.
                diagnostic = {'thread_id': thread_id, 'status': 'deferred',
                              'code': getattr(exc, 'code', None) or 'completion_discovery_failed',
                              'error_type': type(exc).__name__, 'error': str(exc)[:1000],
                              'phase': phase, 'checked_at': time.time()}
                store.set_meta(marker, diagnostic)
                deferred.append(diagnostic)
                # Persist before sending/readback so a later failure cannot turn
                # this discovery failure into an apparently clean worker sweep.
                store.set_meta('codex_results_worker', worker_health())
                continue
            if store.get_meta(marker) is not None:
                store.set_meta(marker, {'thread_id': thread_id, 'status': 'success',
                                        'error': None, 'checked_at': time.time()})
    from backend.core.messaging.wechat_direct.config import load_config
    hooks = {key: {**h, 'key': key} for h in load_config()['chats'] for key in (h['key'], h.get('source_key') or h['key'])}
    for notification in store.pending_codex_notifications():
        hook = hooks.get(notification['hook_key'])
        if hook is None or service.stop_event.is_set():
            continue
        service.poll_once()
        text = notification['text']
        plan = prepare_reply(text, [], private=False, limit=service.config.get('reply_max_chars', 800))
        deliver_reply(store, hook, 0, text, plan, notification_id=notification['id'],
                      sender=service.sender, image_sender=service.image_sender,
                      file_sender=service.file_sender, stop_event=service.stop_event)
    # Native API acceptance and archive echo are distinct evidence. Never resend
    # because the archive is delayed; retry only the read on later sweeps.
    cursor_key = 'codex_result_archive_scan_cursor'
    page_to_verify = store.codex_notifications_awaiting_archive(
        cursor=store.get_meta(cursor_key), limit=20)
    for notification in page_to_verify['notifications']:
        marker = f"codex_result_verification:{notification['id']}"
        if (store.get_meta(marker) or {}).get('status') == 'verified':
            continue
        hook = hooks.get(notification['hook_key'])
        if hook is None:
            continue
        try:
            verification = read_codex_notification_archive(
                notification, hook=hook, source=service.source(hook['account_id']),
                reply_max_chars=service.config.get('reply_max_chars', 800))
        except Exception as exc:
            # A failed archive source must not starve later notifications.
            error = {'notification_id': notification['id'], 'error_type': type(exc).__name__}
            archive_errors.append(error)
            store.set_meta(marker, {'status': 'awaiting_archive', 'checked_at': time.time(),
                                    'error_type': type(exc).__name__})
            continue
        store.set_meta(marker, verification)
    store.set_meta(cursor_key, page_to_verify['next_cursor'])
    store.set_meta('codex_results_worker', worker_health())

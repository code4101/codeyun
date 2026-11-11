"""Attachment preparation shared by initial input and live steering.

A bounded worker prepares voice/article content; polling or steering never
waits for network/downloads, and unready input retains its original resource
identity and an explicit handoff.

Images, files and merged forwards are different: their originals only exist
locally after WeChat's GUI fetched them, and reading them is a mandatory step
before analysis. A single GUI worker downloads them (deterministic vision
executor, no AI) and each message carries an ``attachments`` status:
``loading`` / ``loaded`` (local file paths) / ``failed`` (reason). The agent
loop waits while any is ``loading`` (:func:`attachments_loading`), so the AI
never decides whether to load them.
"""
from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
import inspect
import threading
import time
from pathlib import Path

from backend.core.messaging.wechat_voice import voice_context
from backend.core.messaging.wechat_articles import article_context, message_links
import xml.etree.ElementTree as ET


IMAGE_WAIT_INSTRUCTION = "[图片仅作待解释附件：必须等待图片之后的人工文字说明，再判断用途；不得仅凭图片启动整理、保存、查询或业务操作。]"
ATTACHMENT_MAX_AGE_SECONDS = 6 * 3600  # older history is not fetched automatically
ATTACHMENT_RETRY_SECONDS = 600
ATTACHMENT_INSTRUCTIONS = {
    'loaded': '工程已在交给你之前强制加载附件原件；直接读取 files 中的本地路径理解内容，再分析处理。',
    'loading': '附件仍在由工程下载，尚不可读；不要猜测附件内容。',
    'failed': '工程自动加载附件失败（见 error）；不要猜测附件内容，如实说明缺哪个附件，必要时请发送者补发文字。',
}


def base_message_type(message: dict) -> int | None:
    """WeChat app subtypes occupy the high 32 bits in some archive events."""
    try:
        return int(message.get('message_type') or 0) & 0xFFFFFFFF
    except (ValueError, TypeError):
        return None


def attachment_kind(message: dict) -> str | None:
    """Media originals routed to the shared acquisition interface, including type-43 video."""
    if is_image_message(message):
        return 'image'
    message_type = base_message_type(message)
    if message_type == 43:
        return 'video'
    if message_type != 49:
        return None
    body = str(message.get('text') or '')
    sender = message.get('sender_id', '')
    if sender and body.startswith(sender + ':\n'):
        body = body[len(sender) + 2:]
    try:
        app = ET.fromstring(body).find('appmsg')
    except ET.ParseError:
        return None
    kind = (app.findtext('type') or '').strip() if app is not None else ''
    return {'6': 'file', '19': 'merged_forward'}.get(kind)


def attachments_loading(messages: list[dict]) -> bool:
    return any((m.get('attachments') or {}).get('status') == 'loading' for m in material_messages(messages))


def material_messages(messages: list[dict]):
    """Walk current input and its exact quoted/task dependencies; never infer authority from them."""
    for message in messages:
        yield message
        if source := message.get('quoted_source'):
            yield from material_messages([source])
        yield from material_messages(message.get('related_sources') or [])


def required_material_error(messages: list[dict], requests: list[dict]) -> str | None:
    """Fail closed on files already included in this task, without keyword heuristics.

    Applies equally to initial, manual and live inputs and their dependencies.
    A successful label alone is insufficient: original paths must exist and be
    readable. Text-only merged forwards legitimately have no exported files.
    """
    for message in material_messages(messages):
        state = message.get('attachments') or {}
        kind = state.get('kind') or attachment_kind(message)
        if kind == 'quote' and state.get('status') != 'loaded':
            return state.get('error') or '被引用的原消息尚未完成定位'
        if kind not in {'file', 'merged_forward'}:
            continue
        if state.get('status') != 'loaded':
            return state.get('error') or '文件材料尚未完成加载'
        files = state.get('files') or []
        if not files and (kind == 'file' or forwarded_file_required(message)):
            return '附件加载返回成功，但没有原件路径'
        for item in files:
            path = item.get('path')
            try:
                if not path:
                    raise OSError('missing path')
                with Path(path).open('rb') as stream:
                    stream.read(1)
            except (OSError, ValueError):
                return '附件原件路径不可读取：' + str(path or '未提供路径')
    return None


def forwarded_file_required(message: dict) -> bool:
    """Inspect forward metadata, including nested records, without running file content."""
    body = str(message.get('text') or '')
    if '<msg' not in body:
        return False
    pending = [body[body.index('<msg'):]]
    for _ in range(4):
        more = []
        for xml in pending:
            try:
                root = ET.fromstring(xml)
            except ET.ParseError:
                continue
            for node in root.iter():
                if node.tag == 'dataitem' and node.get('datatype') == '8':
                    return True
                if node.tag in {'recorditem', 'recordxml'} and node.text and node.text.lstrip().startswith('<'):
                    more.append(node.text)
        pending = more
    return False


def archived_quote_source(account: str, chat: str, server_id: int, *, max_depth: int = 3) -> dict | None:
    """Resolve an exact quote in the same account and chat via the archive."""
    from pyxllib.autogui.wechat_accounts import get_account_storage

    rows = get_account_storage(account).list_messages(
        chat, server_id=server_id, limit=2, include_resources=False)['items']
    if len(rows) != 1:
        return None
    row = rows[0]
    result = {'local_id': row['local_id'], 'message_type': int(row['local_type']) & 0xFFFFFFFF,
            'text': row['message_text'], 'sender_id': row.get('sender_username'), 'timestamp': row['create_time']}
    if result['sender_id'] == account:
        from backend.core.messaging.wechat_agent import agent_root
        from backend.core.messaging.wechat_direct.config import chat_key
        from backend.core.messaging.wechat_direct.store import DirectStore
        inputs = DirectStore(agent_root() / 'direct.sqlite').reply_inputs(
            chat_key(chat), result['text'], events_path=agent_root() / 'events.sqlite')
        result['related_sources'] = [m for m in inputs if attachment_kind(m) in {'file', 'merged_forward'}]
        if max_depth > 0:
            from backend.core.messaging.wechat_agent import model_message
            for message in inputs:
                quote = model_message(message).get('quote') or {}
                ref = str(quote.get('svrid') or '')
                if ref.isascii() and ref.isdigit() and 0 < int(ref) < 2**63:
                    nested = archived_quote_source(account, chat, int(ref), max_depth=max_depth-1)
                    if nested:
                        result['related_sources'].extend([nested] if attachment_kind(nested) else
                                                         nested.get('related_sources', []))
        result['related_sources'] = list({m['local_id']: m for m in result['related_sources']}.values())
    return result


def acquire_attachments(account: str, chat: str, local_id: int, *, executor: str = 'vision', stop_event=None) -> dict:
    """Download (if needed) and summarize one message's attachments; never raises."""
    from backend.core.messaging.wechat_resource_acquisition import acquire_message_resources
    try:
        result = acquire_message_resources(account, chat, local_id, allow_gui=True, timeout=240,
                                           executor=executor, stop_event=stop_event)
    except Exception as exc:
        return {'status': 'failed', 'error': f'{type(exc).__name__}: {exc}'[:300]}
    files = [{'data_index': item.get('data_index'), 'kind': item['export'].get('kind'),
              'variant': item['export'].get('variant'), 'path': item['export'].get('stored_path')}
             for item in (result.get('resources') or {}).get('items', [])
             if (item.get('export') or {}).get('readable') and item['export'].get('variant') != 'thumbnail']
    if result.get('pending'):
        gui = result.get('gui') or {}
        vision = gui.get('vision') or {}
        error = gui.get('error') or gui.get('detail') or '附件未能下载'
        if vision.get('error'):
            error = f"{error}；vision: {vision['error']}"
        return {'status': 'failed', 'files': files, 'pending': result['pending'],
                'executor': result.get('transport'), 'error': str(error)[:300]}
    return {'status': 'loaded', 'files': files, 'executor': result.get('transport')}


def is_image_message(message: dict) -> bool:
    """Recognize archive image events, including legacy inputs without a type."""
    if base_message_type(message) == 3:
        return True
    body = str(message.get('text') or '')
    sender = message.get('sender_id', '')
    if sender and body.startswith(sender + ':\n'):
        body = body[len(sender) + 2:]
    try:
        return ET.fromstring(body).find('img') is not None
    except ET.ParseError:
        return False


class MessageContentResolver:
    def __init__(self, *, voice_reader=voice_context, article_reader=article_context,
                 attachment_reader=acquire_attachments, quote_reader=archived_quote_source, clock=time.time):
        self.pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix='wechat-content')
        # GUI downloads share one desktop: one at a time, in arrival order.
        self.gui_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='wechat-attachments')
        self.attachment_reader = attachment_reader
        # Keep the established three-argument injection contract; providers
        # declaring stop_event additionally support cooperative cancellation.
        self.attachment_interruptible = 'stop_event' in inspect.signature(attachment_reader).parameters
        self.attachment_jobs = {}
        self.attachment_stops = {}
        self.attachment_requests = {}
        self.quote_reader = quote_reader
        self.quote_jobs = {}
        self.clock = clock
        self.jobs = {}
        self.lock = threading.RLock()
        self.last_cache_prune = 0.0
        self.voice_reader = voice_reader
        self.article_reader = article_reader

    def _read(self, message, account, chat, private):
        result = self.voice_reader([message], account, chat)
        result = self.article_reader(result, account)[0] if private else result[0]
        # Full article already lives in the provider cache; keep only the bounded
        # injected excerpt and provenance in the in-memory future cache.
        if 'articles' in result:
            result = {**result, 'articles':[{k:v for k,v in a.items() if k!='text'} for a in result['articles']]}
        return result

    def enrich(self, messages, account, chat, *, private):
        with self.lock:
            if time.monotonic() - self.last_cache_prune >= 60:
                self.prune_completed()
            return self._enrich(messages, account, chat, private=private)

    def attach(self, messages, account, chat):
        """Attachments only, no voice/article reads: for history context shown to the AI."""
        with self.lock:
            if time.monotonic() - self.last_cache_prune >= 60:
                self.prune_completed()
            return [{**message, 'attachments': attachments}
                    if (attachments := self._attachments(message, account, chat)) is not None else message
                    for message in messages]

    def prune_completed(self, *, max_entries: int = 1024,
                        max_age_seconds: float = ATTACHMENT_MAX_AGE_SECONDS) -> int:
        """Bound in-memory acquisition receipts; originals remain in provider cache.

        Never evict queued/running jobs: their stop token must remain reachable.
        Completed receipts are removed oldest-first, with all associated retry
        identities and stop tokens. This is retention, never a GUI download.
        """
        if max_entries < 1 or max_age_seconds < 0:
            raise ValueError('缓存容量须大于 0，保留时长须非负')
        with self.lock:
            now = self.last_cache_prune = time.monotonic()
            removed = 0
            for key, (future, started) in sorted(self.attachment_jobs.items(), key=lambda item: item[1][1]):
                if not future.done():
                    continue
                if len(self.attachment_jobs) <= max_entries and now - started <= max_age_seconds:
                    continue
                self.attachment_jobs.pop(key)
                self.attachment_stops.pop(key, None)
                self.attachment_requests.pop(key, None)
                removed += 1
            return removed

    def _attachments(self, message, account, chat, *, explicitly_quoted=False, request_id=None) -> dict | None:
        kind = attachment_kind(message)
        if kind is None or not str(message.get('local_id') or '').isdigit():
            return None
        if (not explicitly_quoted and not message.get('_manual_reply_attempt')
                and self.clock() - float(message.get('timestamp') or 0) > ATTACHMENT_MAX_AGE_SECONDS):
            return {'status': 'failed', 'kind': kind, 'error': '超过6小时的历史附件不自动加载',
                    'instruction': ATTACHMENT_INSTRUCTIONS['failed']}
        key = (account, chat, int(message['local_id']))
        if request_id is None and message.get('_manual_reply_attempt'):
            request_id = (message['local_id'], message['_manual_reply_attempt'])
        job = self.attachment_jobs.get(key)
        requests = self.attachment_requests.setdefault(key, set())
        if (job is not None and job[0].done() and job[0].result().get('status') == 'failed'
                and (time.monotonic() - job[1] > ATTACHMENT_RETRY_SECONDS
                     or request_id is not None and request_id not in requests)):
            if time.monotonic() - job[1] > ATTACHMENT_RETRY_SECONDS:
                requests.clear()
            job = None  # a failed fetch is retried later, never in a tight loop
        if job is None:
            stop = self.attachment_stops[key] = threading.Event()
            job = self.attachment_jobs[key] = (self.gui_pool.submit(self._acquire, key, stop), time.monotonic())
            # A newer request observed while an older acquisition is running
            # remains unclaimed until it can actually retry that failed job.
            if request_id is not None:
                requests.add(request_id)
        status = job[0].result() if job[0].done() else {'status': 'loading'}
        return {**status, 'kind': kind, 'instruction': ATTACHMENT_INSTRUCTIONS[status['status']]}

    def _acquire(self, key, stop):
        if stop.is_set():
            return {'status': 'failed', 'error': '附件下载已取消'}
        try:
            result = (self.attachment_reader(*key, stop_event=stop) if self.attachment_interruptible
                      else self.attachment_reader(*key))
            return {'status': 'failed', 'error': '附件下载已取消'} if stop.is_set() else result
        except Exception as exc:
            return {'status': 'failed', 'error': f'{type(exc).__name__}: {exc}'[:300]}

    def cancel_attachments(self, messages: list[dict], account: str, chat: str) -> None:
        """Cancel queued originals and interrupt running ones after their task gives up.

        Only resources belonging to these exact task inputs are affected. A
        later explicit retry first rechecks archive cache, so completed bytes
        are retained even if cancellation raced with download completion.
        """
        with self.lock:
            for message in material_messages(messages):
                local_id = str(message.get('local_id') or '')
                key = (account, chat, int(local_id)) if local_id.isdigit() else None
                if key not in self.attachment_jobs:
                    continue
                job, started = self.attachment_jobs[key]
                if job.done():
                    continue
                self.attachment_stops[key].set()
                if job.cancel():
                    failed = Future()
                    failed.set_result({'status': 'failed', 'error': '附件下载排队已取消'})
                    self.attachment_jobs[key] = (failed, started)

    def _quoted_source(self, message, account, chat):
        from backend.core.messaging.wechat_agent import model_message

        if (not message.get('_manual_reply_attempt')
                and self.clock() - float(message.get('timestamp') or 0) > ATTACHMENT_MAX_AGE_SECONDS):
            return None
        quote = model_message(message).get('quote') or {}
        server_id = str(quote.get('svrid') or '')
        if not (server_id.isascii() and server_id.isdigit() and len(server_id) <= 19
                and 0 < int(server_id) < 2**63):
            return {'attachments': {'status': 'failed', 'kind': 'quote', 'error': '引用消息缺少有效的原消息 ID'}}
        request_id = (message.get('local_id', message.get('seq')), message.get('_manual_reply_attempt'))
        # A new quote/replay must be able to see a newly synchronized original,
        # rather than inheriting another request's permanently missing result.
        key = (account, chat, int(server_id), request_id)
        job = self.quote_jobs.get(key)
        if job is None:
            if len(self.quote_jobs) >= 128:
                for old, future in list(self.quote_jobs.items()):
                    if future.done():
                        self.quote_jobs.pop(old)
                if len(self.quote_jobs) >= 128:
                    return {'attachments': {'status': 'loading', 'kind': 'quote'}}
            job = self.quote_jobs[key] = self.pool.submit(self.quote_reader, account, chat, int(server_id))
        if not job.done():
            return {'attachments': {'status': 'loading', 'kind': 'quote'}}
        try:
            source = job.result()
        except ValueError as exc:
            return {'attachments': {'status': 'failed', 'kind': 'quote', 'error': str(exc)[:300]}}
        except Exception:
            source = None
        if source is None:
            return {'attachments': {'status': 'failed', 'kind': 'quote', 'error': '归档中未能定位被引用的原消息'}}
        state = self._attachments(source, account, chat, explicitly_quoted=True, request_id=request_id)
        related = [{**m, 'attachments': self._attachments(m, account, chat, explicitly_quoted=True,
                                                        request_id=request_id)}
                   for m in source.get('related_sources', [])]
        return {**source, **({'attachments': state} if state else {}), 'related_sources': related}

    def _enrich(self, messages, account, chat, *, private):
        output = []
        for message in messages:
            attachments = self._attachments(message, account, chat)
            if attachments is not None:
                message = {**message, 'attachments': attachments}
            if base_message_type(message) == 49 and '<refermsg' in str(message.get('text') or ''):
                quoted = self._quoted_source(message, account, chat)
                if quoted is not None:
                    message = {**message, 'quoted_source': quoted}
            media = base_message_type(message) == 34 or (private and message_links(message))
            if not media:
                output.append(message)
                continue
            key = (account, chat, message.get('message_id', message.get('seq')), message.get('text'), private)
            job = self.jobs.get(key)
            # Completed records are evicted first. Bound queue size under bursts.
            if job is None and len(self.jobs) >= 128:
                for old in list(self.jobs):
                    if self.jobs[old][0].done():
                        self.jobs.pop(old)
                        if len(self.jobs) < 128:
                            break
            if job is None and len(self.jobs) < 128:
                job = self.jobs[key] = (self.pool.submit(self._read, dict(message), account, chat, private), time.monotonic())
            if job and job[0].done():
                try:
                    result = job[0].result()
                except Exception:
                    result = None
                if result is not None:
                    output.append(result)
                    # Official transcript/browser cache may be populated later.
                    if time.monotonic()-job[1] > 5 and not (result.get('voice', {}).get('text') or
                            any(a.get('status')=='ok' for a in result.get('articles', []))):
                        self.jobs.pop(key, None)
                    continue
            output.append({**message, 'text':str(message.get('text') or '')+
                '\n[附件内容正在后台准备；此状态不代表识别或读取成功。需要立即读取时使用公共语音/文章接口；'
                '语音可调用 get_account_storage(account_id).voice_message(chat_id, local_id)；'
                '文章可调用 backend.core.messaging.wechat_articles.read_article(url, scope=account_id)。'
                '微信官方转写或内置浏览器操作仍由当前智能体负责，结束后关闭本次新增窗口。]'} )
        return output

    def close(self):
        with self.lock:
            for stop in self.attachment_stops.values():
                stop.set()
        self.pool.shutdown(wait=False, cancel_futures=True)
        self.gui_pool.shutdown(wait=False, cancel_futures=True)

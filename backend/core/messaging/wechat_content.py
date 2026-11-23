"""Incoming WeChat materials, prepared before conversation routing.

A bounded worker prepares voice/article content; polling or steering never
waits for network/downloads, and unready input retains its original resource
identity and an explicit handoff.

Images, files and merged forwards are different: their originals only exist
locally after WeChat's GUI fetched them, and reading them is a mandatory step
before analysis. The account listener starts preparation as messages arrive;
initial routing and live steering both wait on the same receipt. A single
GUI worker downloads originals with the deterministic vision executor.
The engineering gate reports failure if a required original is unavailable.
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
        # The transport declaration survives truncated/unparseable XML. It
        # still requires provider acquisition rather than generic model input.
        return {6: 'file', 19: 'merged_forward'}.get(app_message_subtype(message))
    kind = (app.findtext('type') or '').strip() if app is not None else ''
    if not kind:
        return {6: 'file', 19: 'merged_forward'}.get(app_message_subtype(message))
    return {'6': 'file', '19': 'merged_forward'}.get(kind)


def app_message_subtype(message: dict) -> int | None:
    """Declared archive app subtype, independent of an intact XML body."""
    if base_message_type(message) != 49:
        return None
    try:
        return (int(message.get('message_type') or 0) >> 32) & 0xFFFFFFFF
    except (ValueError, TypeError):
        return None


def attachments_loading(messages: list[dict]) -> bool:
    return any((m.get('attachments') or {}).get('status') == 'loading' for m in material_messages(messages))


def material_messages(messages: list[dict], *, dependency=False):
    """Walk current input and its exact quoted/task dependencies; never infer authority from them."""
    for message in messages:
        if message.get('_material_background') and not dependency:
            continue
        yield message
        if source := message.get('quoted_source'):
            yield from material_messages([source],dependency=True)
        yield from material_messages(message.get('related_sources') or [],dependency=True)


def required_material_error(messages: list[dict], requests: list[dict]) -> str | None:
    """Fail closed on originals already included in this task, without keyword heuristics.

    Applies equally to initial, manual and live inputs and their dependencies.
    A successful label alone is insufficient: original paths must exist and be
    readable. Text-only merged forwards legitimately have no exported files.
    """
    for message in material_messages(messages):
        state = message.get('attachments') or {}
        kind = state.get('kind') or attachment_kind(message)
        if kind == 'quote' and state.get('status') != 'loaded':
            return state.get('error') or '被引用的原消息尚未完成定位'
        if kind not in {'file', 'merged_forward', 'image', 'video'}:
            continue
        if state.get('status') != 'loaded':
            return state.get('error') or '附件材料尚未完成加载'
        if state.get('pending'):
            return '附件仍有未完成加载的原件条目'
        files = state.get('files') or []
        for required in state.get('required_resources') or []:
            if not any(str(item.get('data_index')) == str(required['data_index'])
                       and item.get('kind') == required['kind'] and item.get('variant') != 'thumbnail'
                       for item in files):
                return '附件原件清单不完整：' + str(required['data_index'])
        if not files:
            try:
                needs_file = kind in {'file', 'image', 'video'} or forwarded_file_required(message)
            except ValueError as exc:
                return str(exc)
            if needs_file:
                return '附件加载返回成功，但没有原件路径'
        for item in files:
            if item.get('variant') == 'thumbnail':
                return '附件仅有缩略图，原件尚未完成加载'
            path = item.get('path')
            try:
                if not path:
                    raise OSError('missing path')
                with Path(path).open('rb') as stream:
                    if item.get('md5'):
                        import hashlib
                        digest = hashlib.md5()
                        size = 0
                        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                            size += len(chunk)
                            digest.update(chunk)
                        if digest.hexdigest() != str(item['md5']).lower():
                            return '附件原件内容已变化，须重新获取：' + str(path)
                    else:
                        import os
                        size = os.fstat(stream.fileno()).st_size
                        stream.read(1)
                    if item.get('size') is not None and size != item['size']:
                        return '附件原件大小不符，须重新获取：' + str(path)
            except (OSError, ValueError):
                return '附件原件路径不可读取：' + str(path or '未提供路径')
    return None


def forwarded_file_required(message: dict) -> bool:
    """Prove whether metadata requires original bytes; incomplete inspection raises.

    Escaped nested records need separate XML parses. Exhausting the budget or
    malformed metadata cannot prove a forward is text-only.
    """
    body = str(message.get('text') or '')
    if '<msg' not in body:
        raise ValueError('合并转发原始元数据缺失，无法核验文件依赖')
    pending = [body[body.index('<msg'):]]
    inspected = 0
    for _ in range(16):
        more = []
        for xml in pending:
            inspected += 1
            if inspected > 256:
                raise ValueError('合并转发记录过多，文件依赖尚未完整核验')
            try:
                root = ET.fromstring(xml)
            except ET.ParseError as exc:
                raise ValueError('合并转发元数据无法解析，文件依赖尚未完整核验') from exc
            for node in root.iter():
                if node.tag == 'dataitem' and node.get('datatype') in {'2', '4', '8'}:
                    return True
                if node.tag in {'recorditem', 'recordxml'} and node.text and node.text.lstrip().startswith('<'):
                    more.append(node.text)
        pending = more
        if not pending:
            return False
    if pending:
        raise ValueError('合并转发嵌套过深，文件依赖尚未完整核验')
    return False


def archived_quote_source(account: str, chat: str, server_id: int, *, max_depth: int = 16) -> dict | None:
    """Resolve exact quote dependencies, with cycle detection and shared-node reuse.

    Ordinary multi-turn chains may exceed three replies. Bound independent
    dimensions: depth, 64 unique archive lookups and 256 material messages.
    Exceeding any budget fails closed, never drops original-file dependencies.
    """
    if type(max_depth) is not int or not 0 <= max_depth <= 64:
        raise ValueError('引用解析深度须在 0 到 64 之间')
    from pyxllib.autogui.wechat_accounts import get_account_storage
    storage = get_account_storage(account)
    resolved, visiting, looked_up, materials = {}, set(), set(), set()

    def resolve(server_id, depth):
        if server_id in visiting:
            raise ValueError('引用链存在循环，原附件依赖尚未完整核验')
        if server_id in resolved:
            result, height = resolved[server_id]
            if height > depth:
                raise ValueError('引用链超过解析深度，原附件依赖尚未完整核验')
            return result, height
        if len(looked_up) >= 64:
            raise ValueError('引用链超过 64 条原消息，尚未完整核验')
        looked_up.add(server_id)
        visiting.add(server_id)
        height = 0
        try:
            rows = storage.list_messages(
                chat, server_id=server_id, limit=2, include_resources=False)['items']
            if len(rows) != 1:
                return None, 0
            row = rows[0]
            result = {'local_id': row['local_id'], 'message_type': int(row['local_type']),
                    'text': row['message_text'], 'sender_id': row.get('sender_username'), 'timestamp': row['create_time']}
            from backend.core.messaging.wechat_agent import model_message
            inputs = [result]
            if result['sender_id'] == account:
                from backend.core.messaging.wechat_agent import agent_root
                from backend.core.messaging.wechat_direct.config import chat_key
                from backend.core.messaging.wechat_direct.store import DirectStore
                inputs = [result, *DirectStore(agent_root() / 'direct.sqlite').reply_inputs(
                    chat_key(chat), model_message(result)['text'], events_path=agent_root() / 'events.sqlite')]
            related = [m for m in inputs if m is not result]
            # A member quoting another member can carry the same original dependency
            # as a quote of a bot reply. Never silently truncate that chain.
            for message in inputs:
                quote = model_message(message).get('quote') or {}
                if not quote:
                    continue
                ref = str(quote.get('svrid') or '')
                if not (ref.isascii() and ref.isdigit() and len(ref) <= 19 and 0 < int(ref) < 2**63):
                    raise ValueError('引用链中的原消息 ID 无效')
                if depth <= 0:
                    raise ValueError('引用链超过解析深度，原附件依赖尚未完整核验')
                nested, nested_height = resolve(int(ref), depth - 1)
                height = max(height, nested_height + 1)
                if nested is None:
                    raise ValueError('引用链中的原消息未能定位，附件依赖尚未完整核验')
                # Keep the complete intermediate message, not just its file dependency.
                # Flatten sources once so rendering and acquisition do not repeat an
                # increasingly nested copy of the same historical chain.
                related.append({k: v for k, v in nested.items() if k != 'related_sources'})
                related.extend(nested.get('related_sources', []))
            result['related_sources'] = list({m['local_id']: m for m in related}.values())
            materials.update(m['local_id'] for m in [result, *result['related_sources']])
            if len(materials) > 256:
                raise ValueError('引用链原材料超过 256 条，尚未完整核验')
            resolved[server_id] = (result, height)
            return result, height
        finally:
            visiting.remove(server_id)

    return resolve(server_id, max_depth)[0]

def attachment_failure(error, diagnostics=None) -> dict:
    """Retain failure-time evidence and put its reason before bounded error prose.

    Cleanup may already have restored focus when this receipt is consumed;
    never replace the provider's original snapshot with a later observation.
    """
    diagnostics = diagnostics if isinstance(diagnostics, dict) else {}
    reason = str(diagnostics.get('reason') or '')[:80]
    return {'status': 'failed', 'error': (f'[{reason}] ' + str(error) if reason else str(error))[:300],
            **({'diagnostics': diagnostics} if diagnostics else {})}


def archived_file_source(account: str, chat: str, suffixes: tuple[str, ...], before: float) -> dict | None:
    """Resolve the nearest prior same-chat original of the requested format."""
    from pyxllib.autogui.wechat_accounts import get_account_storage
    rows = get_account_storage(account).list_messages(chat, message_type='49', limit=100,
                                                       include_resources=False)['items']
    candidates = {}
    for row in rows:
        app = row.get('appmsg') or {}
        title = app.get('title') or ''
        if (app.get('app_type') == 6 and Path(title).suffix.lower() in suffixes
                and float(row['create_time']) <= before):
            # Duplicate shares of the same bytes are one candidate. Filenames
            # alone cannot distinguish successive revisions of a document.
            candidates.setdefault(app.get('md5') or row['local_id'], row)
    nearest = max((row['create_time'] for row in candidates.values()), default=None)
    matches = [row for row in candidates.values() if row['create_time'] == nearest]
    if len(matches) > 1:
        raise ValueError('群里有多份对应格式的文件，请引用要读取的原文件')
    row = next(iter(matches), None)
    if row is None:
        return None
    return {'local_id': row['local_id'], 'message_type': row['local_type'], 'text': row['message_text'],
            'sender_id': row.get('sender_username'), 'timestamp': row['create_time']}


def acquire_attachments(account: str, chat: str, local_id: int, *, executor: str = 'vision', stop_event=None) -> dict:
    """Download (if needed) and summarize one message's attachments; never raises."""
    from backend.core.messaging.wechat_resource_acquisition import acquire_message_resources
    try:
        result = acquire_message_resources(account, chat, local_id, allow_gui=True, timeout=240,
                                           executor=executor, stop_event=stop_event)
    except Exception as exc:
        return attachment_failure(f'{type(exc).__name__}: {exc}', getattr(exc, 'diagnostics', None))
    files = [{'data_index': item.get('data_index'), 'kind': item['export'].get('kind'),
              'variant': item['export'].get('variant'), 'path': item['export'].get('stored_path'),
              **({key: value for key, value in {
                  'md5': item['export'].get('md5'),
                  'size': item['export'].get('decoded_size', item['export'].get('size'))}.items() if value is not None}
                 if item['export'].get('kind') == 'file' else {})}
             for item in (result.get('resources') or {}).get('items', [])
             if (item.get('export') or {}).get('readable') and item['export'].get('variant') != 'thumbnail']
    readback = {'readback_errors': result['readback_errors']} if result.get('readback_errors') else {}
    if 'required_resources' in result:
        readback['required_resources'] = result['required_resources']
    if result.get('pending'):
        gui = result.get('gui') or {}
        vision = gui.get('vision') or {}
        error = (gui.get('error') or gui.get('detail') or
                 next((item.get('error') for item in result.get('readback_errors', []) if item.get('error')), None)
                 or '附件未能下载')
        if vision.get('error'):
            error = f"{error}；vision: {vision['error']}"
        return {**attachment_failure(error, gui.get('diagnostics')), 'files': files,
                'pending': result['pending'], 'executor': result.get('transport'), **readback}
    return {'status': 'loaded', 'files': files, 'executor': result.get('transport'), **readback}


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
                 attachment_reader=acquire_attachments, quote_reader=archived_quote_source,
                 file_source_reader=archived_file_source, clock=time.time):
        self.pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix='wechat-content')
        # GUI downloads share one desktop: one at a time, in arrival order.
        self.gui_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='wechat-attachments')
        self.attachment_reader = attachment_reader
        # Keep the established three-argument injection contract; providers
        # declaring stop_event additionally support cooperative cancellation.
        self.attachment_interruptible = 'stop_event' in inspect.signature(attachment_reader).parameters
        self.attachment_jobs = {}
        self.attachment_stops = {}
        self.attachment_owners = {}
        self.cancelled_requests = {}
        self.attachment_requests = {}
        self.quote_reader = quote_reader
        self.file_source_reader = file_source_reader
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

    def prepare_incoming(self, messages, account, chat):
        """Start or read transport preparation, independent of model routing.

        Task-specific discovery (e.g. a request for an earlier spreadsheet)
        has a separate entry point. Incoming media and explicit quotes carry
        their own identity and never need a question to start downloading.
        """
        with self.lock:
            if time.monotonic() - self.last_cache_prune >= 60:
                self.prune_completed()
            prepared = [self._prepare_transport(message, account, chat) for message in messages]
            return [{**message, '_transport_prepared': True} if not attachments_loading([message]) else message
                    for message in prepared]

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
                self.attachment_owners.pop(key, None)
                removed += 1
            self.cancelled_requests = {key: at for key, at in self.cancelled_requests.items()
                                       if now - at <= ATTACHMENT_MAX_AGE_SECONDS}
            if len(self.cancelled_requests) > 1024:
                self.cancelled_requests = dict(sorted(self.cancelled_requests.items(),
                                                       key=lambda item: item[1])[-1024:])
            return removed

    def _attachments(self, message, account, chat, *, explicitly_quoted=False, request_id=None, owner_id=None) -> dict | None:
        kind = attachment_kind(message)
        if kind is None or not str(message.get('local_id') or '').isdigit():
            return None
        owner_id = owner_id or message.get('_attachment_request_id')
        if owner_id and (account, chat, owner_id) in self.cancelled_requests:
            return {'status': 'failed', 'kind': kind, 'error': '所属任务已取消，未启动附件下载',
                    'instruction': ATTACHMENT_INSTRUCTIONS['failed']}
        if (not explicitly_quoted and not message.get('_manual_reply_attempt')
                and self.clock() - float(message.get('timestamp') or 0) > ATTACHMENT_MAX_AGE_SECONDS):
            return {'status': 'failed', 'kind': kind, 'error': '超过6小时的历史附件不自动加载',
                    'instruction': ATTACHMENT_INSTRUCTIONS['failed']}
        key = (account, chat, int(message['local_id']))
        if request_id is None and message.get('_manual_reply_attempt'):
            request_id = (message['local_id'], message['_manual_reply_attempt'])
        if request_id is None and owner_id:
            request_id = ('task', owner_id)
        job = self.attachment_jobs.get(key)
        requests = self.attachment_requests.setdefault(key, set())
        if (job is not None and job[0].done() and job[0].result().get('status') == 'loaded'
                and request_id is not None and request_id not in requests):
            # A receipt outlives its file when cache cleanup/moves occur. A new
            # explicit request may repair that material once through the same
            # cache-first provider; repeated polling must never redownload.
            cached = {**message, 'attachments': {**job[0].result(), 'kind': kind}}
            if required_material_error([cached], []):
                job = None
            else:
                requests.add(request_id)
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
        if owner_id:
            self.attachment_owners[key] = owner_id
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
            return attachment_failure(f'{type(exc).__name__}: {exc}', getattr(exc, 'diagnostics', None))

    def cancel_attachments(self, messages: list[dict], account: str, chat: str) -> None:
        """Cancel queued originals and interrupt running ones after their task gives up.

        Only resources belonging to these exact task inputs are affected. A
        later explicit retry first rechecks archive cache, so completed bytes
        are retained even if cancellation raced with download completion.
        """
        with self.lock:
            for root in messages:
                owner = root.get('_attachment_request_id')
                for message in material_messages([root]):
                    local_id = str(message.get('local_id') or '')
                    key = (account, chat, int(local_id)) if local_id.isdigit() else None
                    if key not in self.attachment_jobs:
                        continue
                    # Root task ownership also covers its quote dependencies.
                    # A late legacy cleanup must not stop a replacement job.
                    expected = message.get('_attachment_request_id') or owner
                    if self.attachment_owners.get(key) != expected:
                        continue
                    self._cancel_attachment_job(key)

    def _cancel_attachment_job(self, key):
        job, started = self.attachment_jobs[key]
        if job.done():
            return
        self.attachment_stops[key].set()
        if job.cancel():
            failed = Future()
            failed.set_result({'status': 'failed', 'error': '附件下载排队已取消'})
            self.attachment_jobs[key] = (failed, started)

    def cancel_request(self, account: str, chat: str, request_id: str) -> None:
        """Stop this task's running/queued originals and reject its later arrivals.

        Quote lookup may finish after cancellation; the tombstone prevents that
        result from starting a fresh GUI job. A different task token is free to
        read cache and retry, and other chats' jobs are untouched.
        """
        with self.lock:
            self.cancelled_requests[(account, chat, request_id)] = time.monotonic()
            for key, owner in list(self.attachment_owners.items()):
                if key[:2] == (account, chat) and owner == request_id:
                    self._cancel_attachment_job(key)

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
        owner_id = message.get('_attachment_request_id')
        request_id = (message.get('local_id', message.get('seq')), message.get('_manual_reply_attempt'), owner_id)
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
        except Exception as exc:
            # Transport/archive failures are not evidence of a missing message.
            # Preserve their cause so retry and maintenance target the provider.
            return {'attachments': {**attachment_failure(
                f'引用原消息读取失败：{type(exc).__name__}: {exc}', getattr(exc, 'diagnostics', None)),
                'kind': 'quote'}}
        if source is None:
            return {'attachments': {'status': 'failed', 'kind': 'quote', 'error': '归档中未能定位被引用的原消息'}}
        state = self._attachments(source, account, chat, explicitly_quoted=True, request_id=request_id, owner_id=owner_id)
        related = [{**m, 'attachments': self._attachments(m, account, chat, explicitly_quoted=True,
                                                        request_id=request_id, owner_id=owner_id)}
                   for m in source.get('related_sources', [])]
        return {**source, **({'attachments': state} if state else {}), 'related_sources': related}

    def _requested_file_source(self, message, account, chat):
        suffixes = message['_requested_file_format']
        owner = message.get('_attachment_request_id')
        before = float(message.get('timestamp') or self.clock())
        key = (account, chat, suffixes, before, owner)
        job = self.quote_jobs.get(key)
        if job is None:
            if len(self.quote_jobs) >= 128:
                for old, future in list(self.quote_jobs.items()):
                    if future.done():
                        self.quote_jobs.pop(old)
            if len(self.quote_jobs) < 128:
                job = self.quote_jobs[key] = self.pool.submit(self.file_source_reader, account, chat, suffixes, before)
        if job is None or not job.done():
            return {'attachments': {'status': 'loading', 'kind': 'file'}}
        try:
            source = job.result()
        except Exception as exc:
            return {'attachments': {**attachment_failure(exc, getattr(exc, 'diagnostics', None)), 'kind': 'file'}}
        if source is None:
            return {'attachments': {'status': 'failed', 'kind': 'file',
                                    'error': '群归档中未找到对应格式的原件，请引用原文件'}}
        state = self._attachments(source, account, chat, explicitly_quoted=True, owner_id=owner)
        return {**source, 'attachments': state}

    def _prepare_transport(self, message, account, chat):
        cached = message.get('_transport_prepared')
        if cached:
            return message
        attachments = self._attachments(message, account, chat)
        if attachments is not None:
            message = {**message, 'attachments': attachments}
        if base_message_type(message) == 49 and (app_message_subtype(message) == 57
                or '<refermsg' in str(message.get('text') or '')):
            quoted = self._quoted_source(message, account, chat)
            if quoted is not None:
                message = {**message, 'quoted_source': quoted}
        return message

    def _enrich(self, messages, account, chat, *, private):
        output = []
        for message in messages:
            if message.get('_material_background'):
                output.append({k:v for k,v in message.items() if k not in {'attachments','quoted_source'}})
                continue
            message = self._prepare_transport(message, account, chat)
            if message.get('_requested_file_format'):
                source = self._requested_file_source(message, account, chat)
                message = {**message, 'related_sources': [*(message.get('related_sources') or []), source]}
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

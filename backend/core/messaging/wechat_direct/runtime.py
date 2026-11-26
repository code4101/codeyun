"""直连机器人在 WechatAgentService 内的运行时：每个聊天一个 worker 线程，加 /btw、/bot role 后台执行器。

只由 WechatAgentService.start（direct.json 有启用聊天时）或首次 /bot direct 创建；出错只记录，不影响旧线程。
所有线程登记进 service.workers，服务 stop 时随 stop_event 收尾。
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from functools import partial
import logging
import threading
import time
import uuid

from backend.core.agents import session_relay
from backend.core.messaging.wechat_trigger import auto_trigger
from backend.core.messaging.wechat_direct import attachments, commands, compose, output
from backend.core.messaging.wechat_direct import config as direct_config
from backend.core.messaging.wechat_content import MessageContentResolver, attachments_loading
from backend.core.messaging.wechat_direct.store import DirectStore, read_inbox
from backend.core.messaging.wechat_direct.worker import DirectWorker, select_relay

logger = logging.getLogger(__name__)

BTW_PREFIX = '（插话）'
BTW_TOOLS = ['Read', 'Grep', 'Glob']
BTW_IDLE_SECONDS = 180
ROLE_PROMPT = ('用户要为微信群「{title}」配置机器人职责，原话如下：\n{description}\n\n'
               '请检索相关的项目文档、数据目录和已有功能，写一段该群的职责预设，供以后每次对话作为背景。'
               '要求：150 字以内，纯文本；写清楚负责什么业务，常用的数据或页面在哪里（给出路径或地址）；'
               '只写检索得到的事实，查不到的不要编；只输出预设正文。')


def native_text_sender(service):
    def send(account_id: str, chat_id: str, text: str):
        sender = service.sender
        if sender is None:
            from backend.core.messaging.wechat_text_transport import send_text
            sender = send_text
        return sender(chat_id, text, sender_account_id=account_id)
    return send


class DirectRuntime:
    def __init__(self, service, *, store: DirectStore | None = None, relay=None, sender=None,
                 summarize=output.qwen_summarize, worker_factory=DirectWorker, start_threads: bool = True,
                 attachment_sender=None, content=None, wake_judge=None, quote_sender=None):
        from backend.core.messaging.wechat_agent import agent_root
        from backend.core.settings import get_settings
        self.service = service
        self.store = store or DirectStore(agent_root() / 'direct.sqlite')
        if relay is None:
            from backend.core.agents.cx_runner import CxRunner
            from backend.core.agents.dot_relay import DotRelay
            from backend.core.agents.lingnet_relay import LingnetRelay
            root = get_settings().data_dir / 'session-relay'
            relay = {'cx': session_relay.SessionRelay(CxRunner(), root=root),
                     'dot': DotRelay(root=get_settings().data_dir / 'dot-relay'),
                     'peer': LingnetRelay(root=get_settings().data_dir / 'lingnet-relay')}
        self.relay = relay  # 单个 relay，或 {'cx': ..., 'dot': ...}
        if quote_sender is None and sender is None:  # 与旧版处理器同一个引用发送器（reply_quoting）
            quote_sender = getattr(service, 'quote_sender', None)
        self.quote_sender = quote_sender
        self.sender = sender or native_text_sender(service)
        self.summarize, self.worker_factory, self.start_threads = summarize, worker_factory, start_threads
        self.attachment_sender = attachment_sender
        self.attachment_options: dict = {}  # 测试可注入 verify / wait / retry_delay 等
        self.wake_judge = wake_judge  # None：worker 默认的本地 qwen 判断
        # 直连与公共入口共用原件获取：默认确定性 vision，AI 执行器须显式选择。
        self.content = content or MessageContentResolver(attachment_reader=attachments.direct_attachment_reader)
        self.prompt_dir = agent_root() / 'direct-prompts'
        self.workers: dict[str, DirectWorker] = {}
        self.btw_pools: dict[str, ThreadPoolExecutor] = {}  # 每个聊天一个，/btw 串行
        self.role_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='wechat-direct-role')
        self.lock = threading.RLock()
        self.store.recover()

    # ---- worker ----
    def sync(self) -> list[str]:
        """为 direct.json 中尚未运行的聊天启动 worker；关闭的聊天由 worker 自己空转。"""
        started = []
        with self.lock:
            for chat in direct_config.load_config()['chats']:
                if chat['key'] in self.workers:
                    continue
                worker = self.worker_factory(
                    chat['key'], load_chat=self._load_chat, store=self.store,
                    read_events=partial(read_inbox, self.service.store.path),
                    latest_seq=lambda account, chat_id: self.service.store.latest_sequence(account),
                    relay=self.relay, sender=self.sender, prompt_dir=self.prompt_dir, summarize=self.summarize,
                    enrich=self.content.enrich, stop_event=self.service.stop_event,
                    prepare_incoming=getattr(self.content, 'prepare_incoming', None),
                    cancel_materials=getattr(self.content, 'cancel_attachments', None),
                    cancel_request=getattr(self.content, 'cancel_request', None),
                    read_turn_inputs=partial(self.store.turn_input_events, events_path=self.service.store.path),
                    control_reader=self.control_state,
                    attachment_sender=self.attachment_sender,
                    **({'wake_judge': self.wake_judge} if self.wake_judge else {}),
                    **({'quote_sender': self.quote_sender} if self.quote_sender else {}))
                self.workers[chat['key']] = worker
                if self.start_threads:
                    thread = threading.Thread(target=worker.run, name='wechat-direct-' + chat['key'], daemon=True)
                    thread.start()
                    self.service.workers.append(thread)
                started.append(chat['key'])
        return started

    def prepare_ingress(self, *, account_id: str | None = None) -> None:
        """Start media reads for registered chats even when their agents are idle or busy.

        The persisted cursor is independent of the model's delivery cursor.
        It advances past settled inputs only, so a restart can resume an
        interrupted download even if the message never addressed the robot.
        """
        archive = self.service.store
        for chat in direct_config.load_config()['chats']:
            account, chat_id = chat['account_id'], chat['chat_id']
            if ((account_id is not None and account != account_id)
                    or not chat.get('enabled', True) or account not in self.service.config['accounts']):
                continue
            key = 'incoming_materials:' + chat['key']
            upper = archive.latest_sequence(account)
            cursor = archive.get_meta(key)
            if cursor is None:
                cursor = min(upper, max(self.store.cursor(chat['key']),
                    getattr(self.service, 'first_poll_sequence', {}).get(account, upper)))
                archive.set_meta(key, cursor)
            if cursor >= upper:
                continue
            events, commands = read_inbox(archive.path, account, chat_id, cursor, limit=50)
            events = [event for event in events if event['seq'] <= upper]
            prepared = self.content.prepare_incoming(
                [event for event in events if event['seq'] not in commands], account, chat_id)
            pending = {event['seq'] for event in prepared if attachments_loading([event])}
            through = cursor
            for event in events:
                if event['seq'] in pending:
                    break
                through = event['seq']
            if not pending and len(events) < 50:
                through = upper
            if through > cursor:
                archive.set_meta(key, through)

    def control_state(self, chat: dict) -> dict:
        from backend.core.messaging.wechat_direct.control import state
        unavailable = (bool(getattr(self.service, 'last_error', None))
                       or hasattr(self.service, 'last_poll_at') and self.service.last_poll_at is None)
        return {**state(chat), 'listener_unavailable': unavailable}

    @staticmethod
    def _load_chat(key: str) -> dict | None:
        return next((c for c in direct_config.load_config()['chats'] if c['key'] == key), None)

    def relay_for(self, chat: dict):
        return select_relay(self.relay, chat)

    def close(self):
        """Drain background senders before the listener releases process ownership."""
        for pool in [self.role_pool, *self.btw_pools.values()]:
            pool.shutdown(wait=True, cancel_futures=True)
        for worker in self.workers.values():
            pool = worker.attachment_executor
            if pool is not None:
                pool.shutdown(wait=True, cancel_futures=True)
        self.content.close()

    def reset_wake(self, key: str, minutes: int):
        worker = self.workers.get(key)
        if worker:
            worker.reset_wake(minutes)

    def is_busy(self, key: str) -> bool:
        worker = self.workers.get(key)
        return bool(worker and (worker.runtime is not None or worker.attempt is not None))

    def cancel_turn(self, key: str):
        # /new and /bot off must also cancel unclaimed classifier recoveries.
        # Otherwise a recovered old question can revive after the new session starts.
        self.store.discard_wake_recovery(key)
        self.store.set_follow_until(key, 0)
        worker = self.workers.get(key)
        if worker:
            worker.reset_wake(0)
            worker.cancel()

    def skip_disabled(self, chat: dict):
        through = self.service.store.latest_sequence(chat['account_id'])
        self.store.ensure_chat(chat['key'], through)
        self.store.skip_through(chat['key'], through)

    # ---- 命令 ----
    def register(self, account_id: str, row: dict, *, role: str = '', agent: str = 'cx') -> str:
        from backend.core.messaging.wechat_agent import OWNER_ACCOUNT, ROOT_DIR
        from backend.core.messaging.wechat_group_registration import chat_display_name
        chat_id = row['chat_id']
        group = chat_id.endswith('@chatroom')
        title = chat_display_name(self.service.source(account_id), chat_id)
        chat = direct_config.create_chat(account_id, chat_id, title,
                    bot_name=commands.leading_mention_name(row['event']) or '机器人', cwd=str(ROOT_DIR),
                    owner=OWNER_ACCOUNT, agent=agent, member_count=compose.member_count([row['event']]))
        current = direct_config.load_config()
        direct_config.save_config({**current, 'chats': [*current['chats'], chat]}, expected_config=current)
        self.store.ensure_chat(chat['key'], row['seq'])  # 从登记命令之后开始，不补历史
        self.sync()
        if role:
            self.submit_role(direct_config.find_chat(account_id, chat_id), row, role, reply_prefix='已登记为直连机器人。')
            return commands.ASYNC
        return f"已登记为直连机器人（称呼：{chat['bot_name']}，智能体：{agent}）"

    def status_text(self, chat: dict) -> str:
        worker = self.workers.get(chat['key'])
        live = worker.runtime_status() if worker else None
        wake_state = worker.wake_status(chat) if worker else None
        lines = commands.status_lines(chat, self.store.latest_turn(chat['key']), live, now=time.time(), wake=wake_state)
        delivery = self.store.delivery_status(chat['key'])
        if delivery['pending_send_ids']:
            lines.append('交付：附件或消息仍在发送，尚未完成')
        if delivery['failed_send_ids']:
            lines.append('交付：有附件或消息发送失败')
        pending = self.store.uncertain_sends(chat['key'])
        if pending:
            lines.append('发送待核验（已暂停新任务）：' + '、'.join(str(r['id']) for r in pending))
        return '\n'.join(lines)

    def status_all(self) -> str:
        return '\n\n'.join(self.status_text(c) for c in direct_config.load_config()['chats']) or '尚未登记机器人'

    def activity_status(self) -> dict:
        """Bounded live progress for the service heartbeat; no prompts, input bodies or session ids."""
        with self.lock:
            workers = list(self.workers.items())
        activity = {}
        for key, worker in workers:
            live = worker.runtime_status()
            if live:
                activity[key] = {k: v for k, v in live.items() if k in {
                    'phase', 'turn_id', 'elapsed_seconds', 'idle_seconds', 'wait_seconds', 'latest'}}
                activity[key]['observed_at'] = time.time()
        return activity

    def send_full(self, chat: dict, row: dict):
        turn = self.store.latest_turn(chat['key'])
        if not turn or not turn.get('raw_text'):
            return '还没有可以查看全文的回复'
        self._finish_command(row, output.full_parts(turn['raw_text']), kind='full')
        return commands.ASYNC

    def retry_turn(self, chat: dict, turn_id: int | None = None) -> str:
        """Owner-requested replay uses the failed turn's durable input manifest."""
        if not chat.get('enabled', True):
            return '机器人已关闭，请先开启再重试'
        turn = self.store.turn(turn_id) if turn_id is not None else self.store.latest_turn(chat['key'])
        if turn is None:
            return '还没有可重试的任务'
        try:
            result = self.store.queue_turn_retry(chat['key'], turn['id'], events_path=self.service.store.path)
        except ValueError as exc:
            return str(exc)
        successor = self.store.turn(result['turn_id']) if result['turn_id'] else None
        if successor:
            return f"该任务已建立后续任务 {successor['id']}，可用 /status 查看进度"
        return f"已排队重试任务 {turn['id']}，将重新准备原消息和附件"

    def submit_btw(self, chat: dict, row: dict, question: str):
        pool = self.btw_pools.setdefault(chat['key'], ThreadPoolExecutor(max_workers=1,
                                         thread_name_prefix='wechat-direct-btw-' + chat['key']))
        pool.submit(self._guard, self.run_btw, chat, row, question)
        return commands.ASYNC

    def run_btw(self, chat: dict, row: dict, question: str):
        """在主线会话的分叉上提问；分叉用完即弃，问题和回复都不进主线。"""
        main = chat['session_id']
        relay = self.relay_for(chat)
        exists = getattr(relay, 'session_exists', None)
        forkable = exists(chat['cwd'], main) if exists else False
        prompt_file = self.prompt_dir / f"{chat['key']}.btw.md"
        prompt_file.parent.mkdir(parents=True, exist_ok=True)
        prompt_file.write_text(compose.system_prompt(chat, private=chat['kind'] == 'private'), encoding='utf-8')
        result = self.relay_for(chat).run(cwd=chat['cwd'], session_id=main if forkable else str(uuid.uuid4()), text=question,
                                resume=forkable, fork=forkable, allowed_tools=BTW_TOOLS,
                                idle_timeout=BTW_IDLE_SECONDS, tool_idle_timeout=BTW_IDLE_SECONDS,
                                stop_event=self.service.stop_event, system_prompt_file=str(prompt_file))
        items = []
        if result.ok:
            body, items = attachments.split_attachments(result.text)
            items = attachments.guard_paths(items, cwd=chat['cwd'], writer=False)  # /btw 是只读轮次
            rendered = output.render_reply(body, limit=chat['summary_limit'], question=question,
                                           summarize=self.summarize, rewrite=chat.get('qwen_rewrite', True)) \
                if body else {'text': ''}
            text = BTW_PREFIX + (rendered['text'] or '附件见下')
        else:
            rendered, text = None, f'{BTW_PREFIX}没能完成：{result.error[:120]}'
        self.store.record_btw(chat['key'], seq=row['seq'], question=question, raw_text=result.text,
                              sent_text=text, status=result.status)
        self._finish_command(row, output.split_wechat_text(text, output.FULL_PART_CHARS), kind='btw')
        worker = self.workers.get(chat['key'])
        if worker and result.ok:
            worker.touch_wake()  # /btw 回复也算一次交互
        if items:  # /btw 本身已在后台线程，附件直接在这里逐个发
            attachments.deliver(self.store, chat['key'], chat, items, turn_id=None,
                                attachment_sender=self.attachment_sender, stop_event=self.service.stop_event,
                                notify=lambda text: self._attachment_notice(chat, text), **self.attachment_options)

    def submit_role(self, chat: dict, row: dict, description: str, *, reply_prefix: str = ''):
        self.role_pool.submit(self._guard, self.run_role, chat, row, description, reply_prefix)
        return commands.ASYNC

    def run_role(self, chat: dict, row: dict, description: str, reply_prefix: str = ''):
        result = self.relay_for(chat).run(cwd=chat['cwd'], session_id=str(uuid.uuid4()), resume=False,
                                text=ROLE_PROMPT.format(title=chat['title'], description=description),
                                allowed_tools=list(session_relay.READ_ONLY_TOOLS), stop_event=self.service.stop_event)
        if result.ok and result.text.strip():
            commands.update_chat(chat['key'], role=result.text.strip())
            text = f'{reply_prefix}职责预设已更新（下一轮生效）：\n{result.text.strip()}'
        else:
            text = f'{reply_prefix}职责预设生成失败：{result.error[:120]}'
        self._finish_command(row, output.split_wechat_text(text, output.FULL_PART_CHARS), kind='notice')

    def _attachment_notice(self, chat: dict, text: str):
        if not attachments.is_group_chat(chat['chat_id']):
            return self._notice(chat, text)
        from backend.core.messaging.wechat_agent import OWNER_ACCOUNT
        self._notice({**chat, 'chat_id': OWNER_ACCOUNT}, attachments.owner_notice(
            chat.get('title') or chat['chat_id'], text, retry=attachments.OWNER_RETRY_NOTE))

    def _notice(self, chat: dict, text: str):
        """独立的一条提示（不是回复附注），记 sends kind=notice。"""
        send_id = self.store.begin_send(chat['key'], text, kind='notice', turn_id=None)
        try:
            result = self.sender(chat['account_id'], chat['chat_id'], text)
        except Exception as exc:
            self.store.finish_send(send_id, 'uncertain', {'error': f'{type(exc).__name__}: {exc}'[:500]})
            return
        self.store.finish_send(send_id, 'sent', result)

    def _guard(self, fn, *args):
        try:
            fn(*args)
        except Exception:
            logger.exception('wechat direct background command failed')

    def _finish_command(self, row: dict, parts: list[str], *, kind: str):
        """命令行 pending → sending → done | uncertain；发送不幂等，不自动重发。"""
        store = self.service.store
        if not store.transition_command(row['seq'], 'pending', 'sending', reply='\n'.join(parts)[:2000]):
            return
        receipts = []
        try:
            for part in parts:
                receipts.append(self.sender(row['account_id'], row['chat_id'], part))
        except Exception as exc:
            store.transition_command(row['seq'], 'sending', 'uncertain',
                                     receipt={'error': str(exc), 'sent_parts': len(receipts), 'kind': kind})
        else:
            store.transition_command(row['seq'], 'sending', 'done', receipt={'parts': receipts, 'kind': kind})


def start_direct_runtime(service) -> DirectRuntime | None:
    """direct.json 存在且有启用聊天时启动；否则返回 None（首次 /bot direct 时再按需创建）。"""
    config = direct_config.load_config()
    if not any(c['enabled'] for c in config['chats']):
        return None
    runtime = DirectRuntime(service)
    runtime.sync()
    return runtime


def ensure_direct_runtime(service) -> DirectRuntime:
    runtime = getattr(service, 'direct', None)
    if runtime is None:
        runtime = service.direct = DirectRuntime(service)
        runtime.sync()
    return runtime

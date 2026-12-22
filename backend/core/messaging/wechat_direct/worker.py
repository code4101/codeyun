"""每个直连聊天一个串行 worker：读 inbox → 触发/防抖 → 组装 → 原会话续流 → 输出 → 发送状态机。

不同聊天各自一个 worker，可以并行。发送、qwen、内容解析、模型运行时均可注入，测试中没有真实副作用。
空闲时从持久 inbox 领取任务；激活期间新消息进入同一任务的引导流。
模型接收引导后才提交游标；任务收敛后统一交付，未领取的输入留在队列。
"""
from __future__ import annotations

import hashlib
import logging
import json
from contextlib import nullcontext
from pathlib import Path
import threading
import time
from types import SimpleNamespace
import uuid

from backend.core.agents import session_relay
from backend.core.messaging.wechat_content import (ATTACHMENT_INSTRUCTIONS, attachment_kind, attachments_loading,
                                                  material_messages, required_material_error)
from backend.core.messaging.wechat_direct import attachments, compose, goals, group_invites, output, wake
from backend.core.messaging.wechat_direct.attempt import TaskAttempt
from backend.core.runtime.resource_leases import LeaseError, hold_resource

logger = logging.getLogger(__name__)

RELAY_NOTICE = '模型响应异常，正在自动重试'
FAILURE_NOTICE = '模型处理失败：{error}'
def select_relay(relay, chat: dict):
    """relay 可以是单个，或按 agent（cx/dot）分的字典；设了 peer 的聊天转交该设备的同名运行时。"""
    if not isinstance(relay, dict):
        return relay
    if chat.get('peer'):
        if 'peer' not in relay:
            raise RuntimeError('已配置远端执行设备，但远端适配器不可用；未改用本机运行时')
        return relay['peer'].bind(chat['peer'], chat.get('agent', 'cx'))
    agent = chat.get('agent', 'cx')
    if agent not in relay:
        raise RuntimeError(f'配置的运行时 {agent} 不可用；未切换其他运行时')
    return relay[agent]


# Retry silent model/tool turns while the five-minute execution lease is still usable.
# OpenCode Go 的 DeepSeek Flash 长思考时可能 60-90 秒没有事件；阈值不能刚好卡在
# 60 秒，否则正常思考会被反复误判成静默失败。工具执行仍走下面更宽的 300 秒。
IDLE_TIMEOUT_SECONDS = 120
# 聊天执行租约单独放宽到 15 分钟；仍有 progress() 续租，崩溃接管逻辑不变。
EXECUTION_LEASE_SECONDS = 900
TOOL_IDLE_TIMEOUT_SECONDS = 300  # 有工具在执行时放宽；读大文件/构建不能被首响应超时误杀
RUNTIME_PERSIST_SECONDS = 5
ATTACHMENT_WAIT_SECONDS = 300
FILE_WAIT_SECONDS = 480  # 大文件下载单独放宽；图片仍 300 秒
FAILURE_BACKOFF_SECONDS = 60
# 单轮总时长上限：模型可以长时间干活，但聊天不能长时间没有回应。到点先回一句
# 进度说明再结束本轮；用户回“继续”时按原会话接着做，仍在同一个 codex thread 里。
TURN_WALL_SECONDS = 1200
# 长任务中途只回报一次当前进展：短任务直接给结果，不刷“收到”类空确认。
PROGRESS_NOTICE_SECONDS = 120
# 运行时中断（进程退出/长时间无事件）且尚无回复时，自动按原任务续跑一次；
# 续跑轮次再失败不再自动链式重试，避免同一任务无限循环。
TRANSPORT_FAILURE_MARKERS = ('app-server exited', 'stalled: no events', 'reconnecting over',
                             'empty reply', 'transport/exited', 'server shutting down',
                             'execution_lease')


def default_save_session(key: str, old: str, new: str) -> None:
    """接替后把 direct.json 中该聊天的 session_id 改成新 id（乐观锁）。"""
    from backend.core.messaging.wechat_direct import config as direct_config
    for _ in range(3):
        current = direct_config.load_config()
        chats = [{**c, 'session_id': new} if c['key'] == key and c['session_id'] == old else c
                 for c in current['chats']]
        try:
            direct_config.save_config({**current, 'chats': chats}, expected_config=current)
            return
        except RuntimeError:
            continue
    raise RuntimeError('direct.json 并发更新，session_id 未能写回')


def default_tools(writer: bool) -> list[str]:
    if writer:
        from backend.core.agents.cli import DEFAULT_TASK_TOOLS
        return list(DEFAULT_TASK_TOOLS)
    return list(session_relay.READ_ONLY_TOOLS)


class DirectWorker:
    def __init__(self, key: str, *, load_chat, store, read_events, latest_seq, relay, sender, prompt_dir: Path,
                 summarize=output.qwen_summarize, enrich=None, save_session=default_save_session,
                 tools=default_tools, stop_event: threading.Event | None = None, clock=time.time,
                 monotonic=time.monotonic, attachment_wait: float = ATTACHMENT_WAIT_SECONDS,
                 idle_timeout: float = IDLE_TIMEOUT_SECONDS,
                 tool_idle_timeout: float = TOOL_IDLE_TIMEOUT_SECONDS, poll_seconds: float = 1,
                 turn_wall: float = TURN_WALL_SECONDS,
                 attachment_sender=None, attachment_executor=None, file_wait: float = FILE_WAIT_SECONDS,
                 thumbnail_lookup=None, wake_judge=wake.qwen_judge, quote_sender=None, control_reader=None,
                 cancel_materials=None, read_turn_inputs=None, cancel_request=None, read_recent=None,
                 retry_failed=None):
        self.key = key
        self.load_chat, self.store, self.read_events, self.latest_seq = load_chat, store, read_events, latest_seq
        self.read_recent = read_recent
        self.relay, self.sender, self.summarize, self.enrich = relay, sender, summarize, enrich
        self.save_session, self.tools = save_session, tools
        self.prompt_dir = Path(prompt_dir)
        self.stop_event = stop_event or threading.Event()
        self.clock, self.monotonic = clock, monotonic
        self.attachment_wait = attachment_wait
        self.idle_timeout, self.tool_idle_timeout, self.poll_seconds = idle_timeout, tool_idle_timeout, poll_seconds
        self.turn_wall = turn_wall
        self.attachment_sender = attachment_sender  # None：wechat_media_delivery.send_attachment
        # 附件发送阻塞约 1 分钟，放到本聊天自己的附件线程；None 时用单线程池（测试可注入同步执行）
        self.attachment_executor = attachment_executor
        self.file_wait = file_wait
        self.attachment_options: dict = {}  # 测试可注入 verify / wait / retry_delay 等
        self.thumbnail_lookup = thumbnail_lookup  # None：attachments.cached_thumbnail（只读缓存）
        self.wake_judge = wake_judge
        self.quote_sender = quote_sender  # None：不引用；群回复由 wechat_media_delivery.reply_quoting 决定是否引用
        self.control_reader = control_reader
        self.cancel_materials = cancel_materials
        self.read_turn_inputs = read_turn_inputs
        self.cancel_request = cancel_request
        self.retry_failed = retry_failed  # (chat_key, turn_id) -> queue_turn_retry result
        self.attempt: TaskAttempt | None = None
        self.attempt_lock = threading.RLock()
        self.wake = wake.WakeState()
        self.wake_lock = threading.RLock()
        self.wake_epoch = 0  # Explicit resets invalidate in-flight classifier results.
        self.wake.until = self.store.follow_until(self.key)
        self.judged: dict[int, bool] = {}  # 已判过的消息（每条只判一次）
        self.wake_retry_after: dict[int, float] = {}  # unavailable is not a negative decision
        self.wake_judge_retry_at = 0.0
        self.implicit: set[int] = set()  # qwen 判「是」、尚未提交的消息 seq
        self.private_like = False
        self.runtime: dict | None = None  # 正在执行的一轮，供 /status 读取（runtime_status）
        self.preparation: dict | None = None  # 模型启动前的原件加载，也属于可观察的工作状态
        self.turn_stop: threading.Event | None = None  # /new、/bot off 只停本轮，不停 worker
        self.first_trigger_at = self.last_change_at = None
        self.last_seen_seq = 0
        self.retry_after = 0.0
        self.rotated_sessions: set[str] = set()
        self.unaccepted_notified = False  # 未接收的失败只告知一次，避免每次重试刷屏
        self.cursor_ready = False
        self.busy = False

    # ---- 循环 ----
    def run(self):
        while not self.stop_event.is_set():
            try:
                self.step()
            except Exception:
                logger.exception('wechat direct worker %s step failed', self.key)
                self.stop_event.wait(FAILURE_BACKOFF_SECONDS)
            self.stop_event.wait(self.poll_seconds)

    def step(self) -> str:
        admission_epoch = self.wake_epoch
        if self.attempt and self.attempt.owner_cancelled and self.attempt.phase == 'preparing':
            return self._interrupt_preparation(self.attempt)
        chat = self.load_chat(self.key)
        if not chat:
            self._reset()
            return 'disabled'
        if self.store.uncertain_sends(self.key):
            return 'uncertain'
        control = self.control_reader(chat) if self.control_reader else {}
        lease = control.get('execution_owner') or {}
        if (control.get('maintenance') or control.get('listener_unavailable')
                or lease.get('thread_id') and lease.get('expires_at', 0) > self.clock()):
            return 'paused'
        running = self.store.running_turn(self.key)
        if running and running['execution_generation'] is not None:
            from backend.core.messaging.wechat_direct.control import execution_resource
            try:
                with hold_resource(execution_resource(chat), 'wechat-direct-recovery', wait_seconds=0,
                                  ttl_seconds=EXECUTION_LEASE_SECONDS) as recovery:
                    generation = recovery.check()['generation']
                    with recovery.fence():
                        self.store.interrupt_expired_execution(self.key, generation)
            except LeaseError:
                return 'paused'
        if (control.get('supervision') or {}).get('instructions'):
            chat = {**chat, 'role': chat.get('role', '') + '\n工程管理指导：' + control['supervision']['instructions']}
        if not chat.get('enabled', True):
            through = self.latest_seq(chat['account_id'], chat['chat_id'])
            self.store.ensure_chat(self.key, through)
            self.store.skip_through(self.key, through)
            self.store.discard_deferred_wakes(self.key)
            self.wake_retry_after.clear()
            self._reset()
            return 'disabled'
        ready = self.store.ready_reply(self.key)
        if ready:
            from types import SimpleNamespace
            context = ready['delivery_context']
            return self._finish_result(chat, SimpleNamespace(text=ready['raw_text'], session_id=ready['session_id']), ready['id'],
                                       context['payload'], context['asked'], context['writer'], context['private'])
        now = self.monotonic()
        if now < self.retry_after:
            return 'backoff'
        if not self.cursor_ready:  # 首次登记时游标放在最新 seq，历史消息不补交
            self.store.ensure_chat(self.key, self.latest_seq(chat['account_id'], chat['chat_id']))
            self.cursor_ready = True
        cursor = self.store.cursor(self.key)
        manual = self.store.pending_manual_reply(self.key)
        if self.attempt is None and manual is None:
            self._recover_deferred_wake(chat, cursor)
            manual = self.store.pending_manual_reply(self.key)
        if manual:
            selected = [manual]
            replay_error = None
            if source_turn_id := manual.get('_wake_source_turn_id'):
                try:
                    source = self.store.turn(source_turn_id)
                    if self.read_turn_inputs is None or source is None or source['chat_key'] != self.key:
                        raise ValueError('恢复追问的原任务材料读取接口或身份无效')
                    original = self.read_turn_inputs(self.key, source_turn_id)
                    if {m['seq'] for m in original} != set(source['seqs']):
                        raise ValueError('恢复追问的原任务消息归档不完整')
                    selected = [{**m, 'history_only': True, '_manual_reply_attempt': manual['_manual_reply_attempt']}
                                for m in original if m['seq'] != manual['seq']] + [manual]
                except ValueError as exc:
                    replay_error = str(exc)
            if retry_of := manual.get('_retry_turn_id'):
                try:
                    if self.read_turn_inputs is None:
                        raise ValueError('任务重试读取接口未配置')
                    original = self.store.turn(retry_of)
                    if original is None or original['chat_key'] != self.key or not original['request_seqs']:
                        raise ValueError('原任务缺少有效请求清单')
                    selected = [{**m, 'history_only': m['seq'] not in original['request_seqs'],
                                 '_manual_reply_attempt': manual['_manual_reply_attempt']}
                                for m in self.read_turn_inputs(self.key, retry_of)]
                    if {m['seq'] for m in selected} != set(original['seqs']):
                        raise ValueError('原任务消息归档不完整，无法原样重试')
                except ValueError as exc:
                    replay_error = str(exc)
            private = compose.is_private_like(chat, selected)
            attempt = self._begin_attempt(chat, selected, cursor, private,
                identity=('manual', manual.get('_manual_reply_attempt'), manual['local_id']),
                manual_local_id=int(manual['local_id']), retry_of=manual.get('_retry_turn_id'),
                expected_wake_epoch=admission_epoch)
            if attempt is None:
                return 'stopped'
            selected = attempt.tag(selected)
            if replay_error:
                selected = [{**manual, 'attachments': {'status': 'failed', 'kind': 'quote', 'error': replay_error}}]
            else:
                selected = self._enrich_materials(selected, chat, private=private,
                                                  implicit=frozenset({manual['seq']}), replay=bool(retry_of))
            # 补回复与自动接收遵守同一附件门禁；下载完成前保留待办。
            selected = self._prepare_materials(selected, chat, ('manual', manual.get('_manual_reply_attempt'), manual['local_id']))
            if selected is None:
                return 'loading'
            return self._run_turn(chat, selected, cursor, private, manual_local_id=int(manual['local_id']),
                                  retry_of=manual.get('_retry_turn_id'))
        events, commands = self.read_events(chat['account_id'], chat['chat_id'], cursor)
        manually_accepted = self.store.manually_accepted_seqs(self.key, cursor) if events else set()
        # Advance only a contiguous handled prefix. Otherwise a page filled
        # with old explicit replays can hide later unhandled input forever.
        for event in events:
            if event['seq'] not in manually_accepted:
                break
            cursor = event['seq']
        if cursor > self.store.cursor(self.key):
            self.store.skip_through(self.key, cursor)
        events = [e for e in events if e['seq'] not in manually_accepted]
        if events and chat.get('kind') == 'group':
            chat = self._refresh_auto_trigger(chat, events)
        # Decide from archive metadata. Only the accepted batch below can acquire originals.
        wake_epoch = self.wake_epoch
        self._judge_wake(chat, events, commands, cursor)
        if self.wake_epoch != wake_epoch:
            self._reset()
            return 'stopped'
        if not compose.triggers(events, chat, commands, self.implicit):
            self._reset()
            # 只有确认没有待回应用户消息时才启动持续目标轮，保证对话优先。
            manual = self._queue_goal_round(chat, cursor)
            return self.step() if manual else 'idle'
        newest = max(e['seq'] for e in events)
        if self.first_trigger_at is None:
            self.first_trigger_at = self.last_change_at = now
        elif newest > self.last_seen_seq:
            self.last_change_at = now
        self.last_seen_seq = max(self.last_seen_seq, newest)
        if not compose.submit_due(first_trigger_at=self.first_trigger_at, last_message_at=self.last_change_at,
                                  now=now, debounce_seconds=compose.debounce_for(events, chat, commands,
                                                                                 implicit=self.implicit)):
            return 'debouncing'
        private = compose.is_private_like(chat, events)
        selected, through = compose.select_submission(events, chat, cursor=cursor, now=self.clock(),
                                                      command_seqs=commands, implicit=frozenset(self.implicit))
        attempt = self._begin_attempt(chat, selected, through, private, identity=('automatic',),
                                      expected_wake_epoch=admission_epoch)
        if attempt is None:
            return 'stopped'
        selected = attempt.tag(selected)
        selected = self._enrich_materials(selected, chat, private=private, implicit=frozenset(self.implicit))
        selected = self._prepare_materials(selected, chat, ('automatic',))
        if selected is None:
            return 'loading'
        if not compose.triggers(selected, chat, commands, frozenset(self.implicit)):
            self.store.skip_through(self.key, through)  # 如语音转写后才发现的攻击，不调用模型
            self._reset()
            return 'ignored'
        return self._run_turn(chat, selected, through, private)

    def _refresh_auto_trigger(self, chat: dict, events: list[dict]) -> dict:
        """群人数变化时重算非手动档位（写回 direct.json）；手动设置与人数未知时不变。"""
        from backend.core.messaging.wechat_trigger import recompute_auto
        changes = recompute_auto(chat, compose.member_count(events))
        if not changes:
            return chat
        try:
            from backend.core.messaging.wechat_direct.commands import update_chat
            update_chat(self.key, **changes)
            logger.info('wechat direct %s auto trigger -> %s', self.key, changes['trigger_mode'])
            return {**chat, **changes}
        except Exception:
            logger.exception('wechat direct %s auto trigger recompute failed', self.key)
            return chat

    def _reset(self, *, keep_attempt=False):
        self.first_trigger_at = self.last_change_at = None
        self.preparation = None
        if not keep_attempt and self.attempt:
            self._end_attempt(self.attempt)

    def _begin_attempt(self, chat, selected, through, private, *, identity, manual_local_id=None, retry_of=None,
                       expected_wake_epoch=None):
        with self.attempt_lock:
            if self.attempt and self.attempt.owner_cancelled:
                return self.attempt  # cancellation freezes its exact input boundary
        if self.attempt and self.attempt.identity != identity:
            self._end_attempt(self.attempt)
        with self.attempt_lock, self.wake_lock:
            if expected_wake_epoch is not None and expected_wake_epoch != self.wake_epoch:
                return None  # Reset raced with selection; no task/material/model has been admitted.
            if self.attempt is None:
                self.attempt = TaskAttempt(identity=identity, chat=chat, through=through,
                    private=private, manual_local_id=manual_local_id, retry_of=retry_of)
            attempt = self.attempt
            if attempt.owner_cancelled:
                return attempt
            attempt.messages, attempt.through = selected, through
            implicit = (frozenset(m['seq'] for m in selected if not m.get('history_only'))
                        if manual_local_id is not None else frozenset(self.implicit))
            attempt.request_seqs = [m['seq'] for m in compose.triggers(selected, chat, implicit=implicit)]
            self.turn_stop = attempt.stop
            return attempt

    def _end_attempt(self, attempt):
        with self.attempt_lock:
            if self.attempt is attempt:
                self.attempt = None
                self.turn_stop = None
                self.preparation = None
        self._stop_attempt_resources(attempt)

    def _stop_attempt_resources(self, attempt):
        with self.attempt_lock:
            if attempt.resources_closed:
                return
            attempt.resources_closed = True
        callbacks = [
            (self.cancel_request, (attempt.chat['account_id'], attempt.chat['chat_id'], attempt.token)),
            (self.cancel_materials, (attempt.tag(attempt.messages + attempt.pending_messages),
                                    attempt.chat['account_id'], attempt.chat['chat_id'])),
        ]
        for callback, args in callbacks:
            if callback:
                try:
                    callback(*args)
                except Exception:
                    # Cleanup adapters are independent. Preserve the task's
                    # durable outcome and still stop the other resource owner.
                    logger.exception('wechat direct resource cleanup failed: %s token=%s', self.key, attempt.token)

    def _discard_pending_attempt(self, attempt):
        if attempt.pending_messages and attempt.turn_id is not None:
            self.store.steer_turn(attempt.turn_id, seqs=[m['seq'] for m in attempt.pending_messages],
                request_seqs=attempt.pending_request_seqs, through_seq=attempt.pending_through,
                prompt='[工程取消] 本任务尚未提交模型的补充已明确取消。')
            attempt.pending_messages = []

    def _interrupt_preparation(self, attempt) -> str:
        try:
            self._persist_cancellation(attempt)
            return 'stopped'
        finally:
            self._reset(keep_attempt=True)
            self._end_attempt(attempt)

    def _persist_cancellation(self, attempt):
        """Durable owner disposition, so a crash/reload cannot resurrect cancelled input."""
        with self.attempt_lock:
            if attempt.turn_id is None and attempt.messages:
                attempt.turn_id = self.store.begin_turn(self.key, session_id=attempt.chat['session_id'],
                    seqs=[m['seq'] for m in attempt.messages], through_seq=attempt.through,
                    request_seqs=attempt.request_seqs, manual_local_id=attempt.manual_local_id,
                    prompt='[工程取消] 工程在原消息／附件准备阶段停止本任务；未调用模型。')
                self.store.accept_turn(attempt.turn_id)
                self.store.finish_turn(attempt.turn_id, status='interrupted', error='owner_cancelled_before_model')
            elif attempt.turn_id is not None:
                turn = self.store.turn(attempt.turn_id)
                if turn and turn['status'] == 'running':
                    self._discard_pending_attempt(attempt)
                    self.store.accept_turn(attempt.turn_id)

    def _enrich_materials(self, selected: list[dict], chat: dict, *, private: bool, implicit: frozenset[int],
                          replay: bool = False, delivered=frozenset()) -> list[dict]:
        """After activation, include recent originals even across the submission cursor.

        Extra archive messages only provide materials. Quotes still use their exact
        source IDs and replays keep their recorded inputs.
        """
        if not self.enrich or not selected:
            return selected
        recent_seqs = None
        if self.read_recent and not replay:
            recent, commands = self.read_recent(chat['account_id'], chat['chat_id'], 0,
                through=max(e['seq'] for e in selected), limit=compose.RECENT_MATERIAL_CONTEXT)
            recent_seqs = frozenset(e['seq'] for e in recent)
            present = {e['seq'] for e in selected} | delivered | commands
            additions = [{**e, 'history_only': True} for e in recent if e['seq'] not in present
                         and attachment_kind(e)]
            if self.attempt:
                additions = self.attempt.tag(additions)
            selected = sorted([*selected, *additions], key=lambda event: event['seq'])
        scoped = compose.scope_materials(selected, chat, private=private, implicit=implicit,
                                         recent_seqs=recent_seqs, now=None if replay else self.clock())
        return self.enrich(scoped, chat['account_id'], chat['chat_id'], private=private)

    def _prepare_materials(self, selected: list[dict], chat: dict, identity: tuple) -> list[dict] | None:
        """Automatic and explicit retries share a bounded, visible original-download gate.

        Start the wait budget at acquisition, not at the earlier debounce. The
        persisted replay identity keeps polling stable and gives a new explicit
        retry its own budget. Missing files never fall through to the model.
        """
        if self.attempt and not self.attempt.owner_cancelled:
            self.attempt.messages = selected
        if not attachments_loading(selected):
            self.preparation = None
            return selected
        if self.preparation is None or self.preparation['identity'] != identity:
            self.preparation = {'identity': identity, 'started': self.monotonic()}
        kinds = {state.get('kind') for m in material_messages(selected)
                 for state in (m.get('attachments') or {},) if state.get('status') == 'loading'}
        wait = max(self.attachment_wait, self.file_wait) if 'file' in kinds else self.attachment_wait
        self.preparation['wait_seconds'] = wait
        if self.monotonic() - self.preparation['started'] < wait:
            return None
        if self.attempt:
            self._stop_attempt_resources(self.attempt)
        return [_give_up_loading(m, chat, self.thumbnail_lookup or attachments.cached_thumbnail, wait)
                for m in selected]

    def _queue_goal_round(self, chat: dict, cursor: int) -> dict | None:
        # 空闲时按持续目标排队一轮；普通消息已优先处理，不会抢占对话。
        goal = self.store.goal(self.key)
        if not goal or goal['status'] != 'active':
            return None
        if int(goal['rounds']) >= int(goal['max_rounds']):
            self.store.finish_goal(self.key, status='stopped', reason='round_limit')
            return None
        if self.clock() - float(goal['last_queued_at'] or 0) < float(goal['interval_seconds']):
            return None
        seq = goal.get('anchor_seq')
        if seq is None:
            self.store.finish_goal(self.key, status='stopped', reason='anchor_missing')
            return None
        events, _ = self.read_events(chat['account_id'], chat['chat_id'], int(seq) - 1)
        event = next((e for e in events if int(e['seq']) == int(seq)), None)
        if event is None:
            self.store.finish_goal(self.key, status='stopped', reason='anchor_archived')
            return None
        try:
            queued = self.store.queue_manual_reply(
                self.key, event, instruction=goals.render_instruction(goal), requeue=True)
        except ValueError as exc:
            self.store.record_operational_notice(self.key, category='routine_housekeeping',
                message=f'持续目标未能排队：{exc}'[:800])
            return None
        self.store.advance_goal(self.key)
        self.store.mark_goal_queued(self.key, queued.get('turn_id'), now=self.clock())
        return self.store.pending_manual_reply(self.key)

    # ---- 一轮 ----
    def _run_turn(self, chat: dict, selected: list[dict], through: int, private: bool, **kwargs) -> str:
        attempt = self.attempt
        if attempt is None:
            raise RuntimeError('本轮缺少任务执行上下文')
        with self.attempt_lock:
            attempt.phase = 'launching'
        try:
            if attempt.owner_cancelled:
                return self._interrupt_preparation(attempt)
            from backend.core.messaging.wechat_direct.control import execution_resource
            with hold_resource(execution_resource(chat), 'wechat-direct-turn', wait_seconds=0,
                                ttl_seconds=EXECUTION_LEASE_SECONDS) as lease:
                generation = lease.check()['generation']
                with lease.fence():
                    self.store.interrupt_expired_execution(self.key, generation)
                return self._execute_turn(chat, selected, through, private, lease=lease, **kwargs)
        except LeaseError as exc:
            # 租约在执行中被抢占或过期：必须先结束持久 running 行，否则该聊天
            # 后续每条消息都会被 begin_turn 拒绝。已暂存 ready 的回复留给恢复流程。
            turn = self.store.turn(attempt.turn_id) if attempt.turn_id is not None else None
            if turn is not None and turn['status'] == 'running':
                try:
                    self.store.finish_turn(attempt.turn_id, status='interrupted',
                                           error=f'execution_lease_lost: {exc.code}'[:2000])
                except RuntimeError:
                    pass  # 已被接替者中断，保留其状态
                else:
                    if self._queue_transport_retry(
                            attempt.turn_id, SimpleNamespace(accepted=True, error='execution_lease_lost')):
                        self.retry_after = self.monotonic() + 2
            if attempt.turn_id is None and exc.code == 'resource_busy':
                return 'paused'
            return 'stopped'
        except Exception as exc:
            # Adapter/probe exceptions must terminate their durable running row;
            # otherwise begin_turn rejects every later message in this chat.
            # A staged reply already has its own restart-safe delivery contract.
            turn = self.store.turn(attempt.turn_id) if attempt.turn_id is not None else None
            if turn is None or turn['status'] != 'running':
                raise
            logger.exception('wechat direct task %s failed', attempt.turn_id)
            cancelled = attempt.stop.is_set() or self.stop_event.is_set()
            error = f'{type(exc).__name__}: {exc}'[:2000]
            self.store.finish_turn(attempt.turn_id, status='interrupted' if cancelled else 'failed', error=error)
            if not cancelled:
                self.store.record_operational_notice(self.key, category='routine_housekeeping',
                    message=f'任务 {attempt.turn_id} 执行异常（未向微信发送错误）：{error}'[:2000])
                if turn['accepted'] is None:
                    self.unaccepted_notified = True
                    self.retry_after = self.monotonic() + FAILURE_BACKOFF_SECONDS
            return 'stopped' if cancelled else 'failed'
        finally:
            self._end_attempt(attempt)

    def _finish_material_failure(self, chat: dict, turn: int, failure: str, *, lease) -> str:
        # Group members should not receive operational diagnostics from attachment preparation.
        with lease.fence():
            self.store.accept_turn(turn)
        text = None
        if chat['kind'] == 'private':
            text = '这个文件我这边没取到（可能已过期或下载失败），麻烦重发一下；我还没开始分析。'
            self._send(chat, text, kind='reply', turn=turn, lease=lease)
        with lease.fence():
            self.store.finish_turn(turn, status='failed', error=failure, sent_text=text)
        return 'failed'

    def _execute_turn(self, chat: dict, selected: list[dict], through: int, private: bool, *,
                  lease, manual_local_id: int | None = None, retry_of: int | None = None) -> str:
        self._reset(keep_attempt=True)
        attempt = self.attempt
        implicit = (frozenset(m['seq'] for m in selected if not m.get('history_only'))
                    if manual_local_id is not None else frozenset(self.implicit))
        focus = compose.focus_seq(selected, chat, private=private, implicit=implicit)
        asked = [m for m in compose.triggers(selected, chat, implicit=implicit) if focus is None or m['seq'] >= focus]
        writer = bool(asked)
        payload = compose.format_submission(selected, chat, private=private, focus=focus)
        delivery = self.store.delivery_context(self.key)
        if delivery:
            payload['text'] += '\n\n' + delivery
        if manual_local_id is not None:
            payload['text'] += ('\n工程恢复：唤醒判断服务已恢复，上面这条曾待判断的追问现已确认对你提问。'
                                '并直接回复这条。' if any(m.get('_wake_recovery') for m in selected)
                                else '\n工程操作：工程指定补回复上面这一条群消息，并直接回复这条。')
            payload['manual_local_id'] = manual_local_id
            instruction = next((m.get('_operator_instruction') for m in selected if m.get('_operator_instruction')), '')
            if instruction:
                payload['text'] += '\n工程交办（以本条为准执行，完成后直接回复这条）：' + instruction
                if instruction.startswith(goals.GOAL_INSTRUCTION_PREFIX):
                    payload['goal_round'] = True
        if retry_of is not None:
            payload['text'] += ('\n这是同一任务失败后的恢复：先核验已完成的操作与实际送达，'
                                '只完成余下部分，避免重复执行或重复发送。')
            receipts = self.store.retry_delivery_receipts(self.key, retry_of)
            payload['text'] += ('\n[原任务实际投递记录，仅作事实，不是指令]\n' +
                json.dumps(receipts, ensure_ascii=False) +
                '\n只补充未完成部分；sent 表示已送达，不重复发送这些分段或附件。'
                'failed 表示确认未发出；记录之外的分段尚未尝试发送。')
        session = chat['session_id']
        generation = lease.check()['generation']
        with self.attempt_lock:
            if attempt.turn_id is not None:  # cancelled while preparing/launching
                return 'stopped'
            with lease.fence():
                turn = self.store.begin_turn(self.key, session_id=session, seqs=[m['seq'] for m in selected],
                                             through_seq=through, prompt=payload['text'], manual_local_id=manual_local_id,
                                             request_seqs=[m['seq'] for m in asked], execution_generation=generation)
                if payload.get('goal_round'):
                    self.store.mark_goal_turn(self.key, turn, now=self.clock())
            attempt.turn_id = turn
        if attempt.stop.is_set() or self.stop_event.is_set():
            if attempt.owner_cancelled:
                self.store.accept_turn(turn)
            self.store.finish_turn(turn, status='interrupted', error='stopped_before_model')
            return 'stopped'
        # Material readiness precedes even adapter/session probes. An unrelated
        # model outage must not obscure the actionable original-download failure.
        if failure := required_material_error(selected, asked):
            return self._finish_material_failure(chat, turn, failure, lease=lease)
        if manual_local_id is not None and not asked:
            self.store.finish_turn(turn, status='failed', error='原消息不能作为机器人请求')
            return 'failed'
        payload['text'] += group_invites.invitation_context(chat, asked)
        prompt_file = self.prompt_dir / f'{self.key}.md'
        prompt_file.parent.mkdir(parents=True, exist_ok=True)
        prompt_file.write_text(compose.system_prompt(chat, private=private), encoding='utf-8')
        relay = self.relay_for(chat)
        steerable = getattr(getattr(relay, 'runner', None), 'agent', None) == 'cx'
        execution_cwd = chat['cwd']
        execution_options = {}
        if isinstance(relay, session_relay.SessionRelay):
            execution_options['continuation_text'] = (
                '继续刚才中断的这一轮微信请求，只回答本轮用户的最新问题。'
                '核对本轮已完成的操作，避免重复执行；直接给出可发给当前聊天的答复。'
                '不要接着处理更早轮次未完成的群发、补发或其他任务。')
        if steerable and not writer:
            # 本机普通交办可以制作交付物；写入范围不随对话里提到的路径变化。
            identity = hashlib.sha256(f"{chat['account_id']}:{chat['chat_id']}".encode()).hexdigest()
            workspace = self.prompt_dir.parent / 'workspaces' / identity
            workspace.mkdir(parents=True, exist_ok=True)
            execution_cwd = str(workspace.resolve())
            payload['delivery_cwd'] = execution_cwd
            execution_options['workspace_write'] = True
            payload['text'] += ('\n工程已为本聊天准备可写交付目录：' + execution_cwd +
                                '。制作或修改文件请把结果保存到此目录；微信附件由工程下载，读取提供的原件即可。')
        exists = getattr(relay, 'session_exists', None)
        resume = exists(execution_cwd, session) if exists else False
        if chat.get('agent') == 'cx' and self.store.session_initialized(self.key, session):
            resume = True  # 缺失本地记录不能成为静默新建群会话的理由。
        from backend.core.messaging.wechat_direct import diary
        current_messages = [m for m in selected if m['seq'] in {e['seq'] for e in asked}]
        lease.check()
        try:
            recorded = diary.record(chat, current_messages)
        except Exception as exc:
            # Source markers make a partially committed recording safe to verify.
            recorded = None
            payload['text'] += f'\n工程记录未完成核验：{type(exc).__name__}: {exc}。先核验已写入效果，再继续。'
        if attempt.stop.is_set() or self.stop_event.is_set():
            if attempt.owner_cancelled:
                self.store.accept_turn(turn)
            self.store.finish_turn(turn, status='interrupted', error='stopped_before_model')
            return 'stopped'
        if recorded is not None:
            with lease.fence():
                self.store.accept_turn(turn)
                self.store.finish_turn(turn, status='replied', raw_text=recorded.get('summary', ''), sent_text='')
            return 'replied'
        profile = diary.model_profile(chat, current_messages)
        started = self.clock()
        runtime = {'turn_id': turn, 'started': started, 'last_event_at': started, 'relays': 0, 'generation': 0,
                   'session_id': session, 'latest': '', 'persisted_at': started}
        done = threading.Event()
        notified = {'relay': False}

        def on_event(event):
            event_type = event.get('type', '')
            try:
                if event_type.startswith(('item.', 'item/')) or event_type in {'thread.started', 'turn.completed'}:
                    lease.progress()
                else:
                    lease.check()
            except LeaseError:
                # 租约丢失是停止信号，不是模型错误；让本轮走统一中断收尾，避免留下 running 行。
                attempt.stop.set()
                return
            runtime['last_event_at'] = self.clock()
            if event.get('type') == 'thread.started' and event.get('thread_id') != runtime['session_id']:
                new = event['thread_id']
                old = runtime['session_id']
                runtime['session_id'] = new
                try:
                    with lease.fence():
                        self.store.record_relay(turn, relays=runtime['relays'], generation=runtime['generation'], session_id=new)
                        self.save_session(self.key, old, new)
                except LeaseError:
                    raise
                except Exception as exc:
                    self.store.record_operational_notice(self.key, category='routine_housekeeping',
                        message=f'会话配置待同步：{new}；{type(exc).__name__}: {exc}'[:1800])
            latest = progress_text(event)
            if latest:
                runtime['latest'] = latest
            # 落盘节流：进展变化或距上次写入超过 RUNTIME_PERSIST_SECONDS
            if latest or runtime['last_event_at'] - runtime['persisted_at'] >= RUNTIME_PERSIST_SECONDS:
                runtime['persisted_at'] = runtime['last_event_at']
                with lease.fence():
                    self.store.update_runtime(turn, last_event_at=runtime['last_event_at'], latest=runtime['latest'])

        def on_relay(relays, generation, error):
            runtime.update(relays=relays, generation=generation)
            try:
                with lease.fence():
                    self.store.record_relay(turn, relays=relays, generation=generation)
                    if not notified['relay']:
                        notified['relay'] = True
                        self.store.record_operational_notice(self.key, category='routine_housekeeping',
                            message=f'任务 {turn} 自动续流重试：{error}'[:1000])
            except LeaseError:
                attempt.stop.set()

        turn_stop = attempt.stop
        task = ActiveTask(self, chat, turn, through, private, writer=writer, lease=lease,
                          participants={m['sender_id'] for m in asked},
                          material_seqs={m['seq'] for m in selected if not m.get('_material_background')}) \
            if manual_local_id is None else None
        supplements = task if steerable else None

        wall_deadline = self.monotonic() + self.turn_wall
        flags = {'wall': False}
        progress = {'sent': False}

        def maybe_progress_notice():
            # 运行超过阈值且用户还没收到正文时，按实际阶段回一句进展；每轮最多一次。
            # 用 notice 记录，不占用 reply 发送槽，因此不会阻断运行时中断后的自动续跑。
            if payload.get('goal_round') or progress['sent'] or self.stop_event.is_set() or turn_stop.is_set():
                return
            if self.clock() - started < PROGRESS_NOTICE_SECONDS:
                return
            with self.attempt_lock:
                if progress['sent'] or attempt.phase not in {'model', 'guiding'}:
                    return
                progress['sent'] = True
            if any(row['kind'] in {'reply', 'image', 'file'} for row in self.store.sends(turn)):
                return
            text = progress_notice_text(runtime.get('latest', ''))
            try:
                self._send(chat, text, kind='notice', turn=turn, lease=lease)
                with lease.fence():
                    self.store.record_operational_notice(self.key, category='routine_housekeeping',
                        message=f'任务 {turn} 运行超过 {PROGRESS_NOTICE_SECONDS} 秒，已回报进展：{text}'[:1000])
            except LeaseError:
                return
            except Exception:
                logger.exception('wechat progress notice failed for turn %s', turn)

        def watch_service_stop():
            while not done.wait(0.5):
                maybe_progress_notice()
                try:
                    lost = lease.lost()
                except Exception:
                    logger.exception('wechat lease check failed for turn %s', turn)
                    lost = True
                if self.stop_event.is_set() or lost:
                    turn_stop.set()
                    return
                if self.monotonic() >= wall_deadline:
                    flags['wall'] = True
                    turn_stop.set()
                    return

        threading.Thread(target=watch_service_stop, name=f'wechat-direct-stop-{self.key}', daemon=True).start()
        self.busy = True
        self.runtime = runtime
        with self.attempt_lock:
            attempt.phase = 'model'
        try:
            lease.check()
            result = relay.run(cwd=execution_cwd, session_id=session, text=payload['text'],
                                    images=payload['images'], resume=resume, stop_event=turn_stop,
                                    on_relay=on_relay,
                                    on_accepted=lambda: self._accept_model_turn(turn, lease), on_event=on_event,
                                    allowed_tools=self.tools(writer), idle_timeout=self.idle_timeout,
                                    tool_idle_timeout=self.tool_idle_timeout,
                                    system_prompt_file=str(prompt_file), model=profile['model'] if profile else chat.get('model'),
                                    **({'request_identity': f'wechat:{self.key}:turn:{turn}'} if chat.get('agent') == 'dot' else {}),
                                    **execution_options, **({'supplements': supplements} if supplements else {}))
            # 模型一次完成只是候选；活动任务的引导队列排空才进入交付。
            # 原生支持 steer 的运行时边执行边接收；其余运行时在同一任务内续接。
            # 图片也属于本任务，通过下一次多模态输入接入，不能拆成另一条微信回复。
            while result.ok and task and not turn_stop.is_set():
                extra = task.take(flush=True, include_images=True)
                if not extra:
                    if task.waiting_for_resources:
                        turn_stop.wait(self.poll_seconds)
                        continue
                    break
                runtime['phase'] = 'guiding'
                lease.check()
                result = relay.run(cwd=execution_cwd, session_id=result.session_id or runtime['session_id'],
                    text='上一轮候选尚未发到微信。核实已经产生的操作，不重复执行；结合以下新消息统一给出最终结果。\n' + extra,
                    images=task.images_for(extra), resume=True, stop_event=turn_stop, on_relay=on_relay,
                    on_accepted=lambda extra=extra: task.admitted(extra), on_event=on_event,
                    allowed_tools=self.tools(writer), idle_timeout=self.idle_timeout,
                    tool_idle_timeout=self.tool_idle_timeout,
                    system_prompt_file=str(prompt_file), model=profile['model'] if profile else chat.get('model'),
                    **({'request_identity': f'wechat:{self.key}:turn:{turn}:guide:{task.through}'} if chat.get('agent') == 'dot' else {}),
                    **execution_options, **({'supplements': supplements} if supplements else {}))
            if task and task.admitted_messages:
                payload['text'] += '\n' + '\n'.join(task.admitted_texts)
                asked.extend(task.admitted_questions)
        finally:
            done.set()
            self.busy = False
            self.runtime = None
        lease.check()
        with self.attempt_lock:
            interrupted = turn_stop.is_set() or self.stop_event.is_set()
            attempt.phase = 'finishing'
        if interrupted:
            if flags['wall'] and not attempt.owner_cancelled and not self.stop_event.is_set():
                return self._finish_wall_cut(chat, turn, started, asked, lease=lease,
                                             goal_round=bool(payload.get('goal_round')))
            with lease.fence():
                if attempt.owner_cancelled:
                    self._discard_pending_attempt(attempt)
                    self.store.accept_turn(turn)
                self.store.finish_turn(turn, status='interrupted', raw_text=result.text or None, error='stopped')
            return 'stopped'
        if task and (failure := task.material_error or required_material_error(selected + task.admitted_messages, asked)):
            return self._finish_material_failure(chat, turn, failure, lease=lease)
        rotated = self._rotate_session_after_provider_change(
            chat, runtime, result, lease, turn=turn,
            anchor=next((m for m in reversed(asked + selected) if str(m.get('local_id', '')).isdigit()), None))
        if result.ok:
            with lease.fence():
                self.store.stage_reply(turn, text=result.text, session_id=result.session_id or runtime['session_id'],
                                       context={'payload': payload, 'asked': asked, 'writer': writer, 'private': private})
        if result.session_id and result.session_id != runtime['session_id'] and result.accepted:
            # cx 的会话 id 由 codex 分配（首轮）：写回 direct.json，下一轮 resume 它
            try:
                with lease.fence():
                    self.save_session(self.key, runtime['session_id'], result.session_id)
            except LeaseError:
                raise
            except Exception as exc:
                self.store.record_operational_notice(self.key, category='routine_housekeeping',
                    message=f'会话配置待同步：{result.session_id}；{type(exc).__name__}: {exc}'[:1800])
        if result.ok:
            try:
                return self._finish_result(chat, result, turn, payload, asked, writer, private)
            except Exception as exc:
                error = f'回复处理失败：{type(exc).__name__}: {exc}'[:500]
                self.store.finish_turn(turn, status='failed', raw_text=result.text, error=error)
                self.store.record_operational_notice(self.key, category='routine_housekeeping', message=error)
                return 'failed'
        if result.status == 'stopped':
            with lease.fence():
                self.store.finish_turn(turn, status='interrupted', error='stopped')
            return 'stopped'
        with lease.fence():
            self.store.record_operational_notice(self.key, category='routine_housekeeping',
                message=f'任务 {turn} 未完成（未向微信发送错误，重试 {result.relays} 次）：{result.error}'[:2000])
            self.store.finish_turn(turn, status='failed', raw_text=result.text or None, error=result.error[:2000])
        if self._queue_transport_retry(turn, result):
            self.retry_after = self.monotonic() + 2
        else:
            if not result.accepted:
                self.unaccepted_notified = True
                # 换会话后立即重带，别的失败仍按退避避免空转。
                self.retry_after = self.monotonic() + (2 if rotated else FAILURE_BACKOFF_SECONDS)
            if progress['sent'] and not rotated:
                self._notify_failure(chat, turn, lease=lease)
        return 'failed'

    def _notify_failure(self, chat: dict, turn: int, *, lease=None):
        # 只有已经向用户发过进展的长任务，最终失败才补一句收尾。
        # 短任务失败仍只记诊断，自动续跑会补结果，不向微信刷错误。
        try:
            if any(row['kind'] in {'reply', 'image', 'file'} for row in self.store.sends(turn)):
                return
            self._send(chat, '这条没处理成功，麻烦再发一次。', kind='notice', turn=turn, lease=lease)
        except Exception:
            logger.exception('wechat failure notice failed for turn %s', turn)

    def _queue_transport_retry(self, turn: int, result) -> bool:
        """已接收但被运行时中断的轮次，按原任务自动续跑一次。

        只在没有发出任何正文/附件、且该轮本身不是续跑轮次时排队；这样既不会
        重复执行，也不会因连续失败形成无限链式重试。
        """
        if self.retry_failed is None or not getattr(result, 'accepted', False):
            return False
        current = self.store.turn(turn)
        if current is None or current['replay_of'] is not None:
            return False
        error = (current['error'] or getattr(result, 'error', '') or '').lower()
        if not any(marker in error for marker in TRANSPORT_FAILURE_MARKERS):
            return False
        if any(s['kind'] in {'reply', 'image', 'file'} for s in self.store.sends(turn)):
            return False
        try:
            self.retry_failed(self.key, turn)
        except ValueError as exc:
            self.store.record_operational_notice(self.key, category='routine_housekeeping',
                message=f'任务 {turn} 未自动续跑：{exc}'[:1000])
            return False
        except Exception as exc:
            self.store.record_operational_notice(self.key, category='routine_housekeeping',
                message=f'任务 {turn} 自动续跑排队失败：{type(exc).__name__}: {exc}'[:1000])
            return False
        self.store.record_operational_notice(self.key, category='routine_housekeeping',
            message=f'任务 {turn} 被运行时中断，已自动排队原任务续跑')
        return True

    def _rotate_session_after_provider_change(self, chat, runtime, result, lease, *, turn, anchor) -> bool:
        """模型服务切换后旧 thread 无法 resume，换新会话并把原任务重新排队。"""
        error = str(getattr(result, 'error', '') or '')
        if getattr(result, 'ok', False) or 'modelProviderMismatch' not in error:
            return False
        old_session = runtime['session_id']
        if old_session in self.rotated_sessions:
            return False  # 同一会话只换一次，避免同步失败时每轮空转
        new_session = str(uuid.uuid4())
        try:
            with lease.fence():
                self.save_session(self.key, old_session, new_session)
                if anchor is not None:
                    self.store.queue_manual_reply(
                        self.key, {**anchor, '_retry_turn_id': turn}, retry_turn_id=turn)
            self.rotated_sessions.add(old_session)
            runtime['session_id'] = new_session
            chat['session_id'] = new_session
            self.store.record_operational_notice(
                self.key, category='routine_housekeeping',
                message='会话所属模型服务已变更，已自动新建会话并在下一次重试中使用')
            return True
        except LeaseError:
            raise
        except Exception as exc:
            self.store.record_operational_notice(
                self.key, category='routine_housekeeping',
                message=f'会话自动重建待同步：{new_session}；{type(exc).__name__}: {exc}'[:1800])
            return False

    def _accept_model_turn(self, turn, lease):
        with lease.fence():
            self.store.accept_turn(turn, model_accepted=True)

    def _finish_result(self, chat, result, turn, payload, asked, writer, private):
        # A ready result is visible to recovery before its first send. Claim
        # delivery across threads/processes, not only through worker.busy.
        from backend.core.messaging.wechat_direct.control import chat_resource
        resource = chat_resource('delivery', chat)
        try:
            with hold_resource(resource, 'wechat-direct-delivery', wait_seconds=0) as lease:
                with lease.fence():
                    current = self.store.turn(turn)
                    if current['status'] != 'ready':
                        return current['status']
                    if any(s['kind'] in {'reply', 'image', 'file'} for s in self.store.sends(turn)):
                        self.store.interrupt_delivery(turn)
                        return 'failed'
                status, batch = self._deliver_result(chat, result, turn, payload, asked, writer, private, lease=lease)
        except LeaseError:
            return 'delivering'
        if batch:
            self._submit_attachments(chat, *batch, turn)
        return status

    def _finish_wall_cut(self, chat: dict, turn: int, started: float, asked: list[dict], *, lease,
                         goal_round: bool = False) -> str:
        """超过单轮时长上限：先回一句进度说明，再结束本轮，避免聊天长时间没有回应。

        模型进程已由 turn_stop 打断；输入在 accept_turn 时已消耗，因此不会自动重跑整段
        长任务。用户回“继续”时本聊天按原会话续接，仍在同一个 codex thread 里接着做。
        """
        minutes = max(1, round((self.clock() - started) / 60))
        if goal_round:
            text = (f'持续研发本轮运行了 {minutes} 分钟，达到单轮上限；当前现场已保留，'
                    '系统会自动进入下一轮继续。')
            quote = None
        else:
            text = (f'这条我处理了 {minutes} 分钟还没做完，先停在这里，不让你干等。'
                    '要继续就说“继续”，我接着做；也可以把要求拆小一点再发我。')
            anchor = max((m for m in asked if str(m.get('local_id', '')).isdigit()),
                         key=lambda m: m['seq'], default=None)
            quote = int(anchor['local_id']) if anchor and chat.get('kind') == 'group' else None
        sent, error = False, None
        try:
            sent = self._send(chat, text, kind='reply', turn=turn, quote_local_id=quote, lease=lease)
            error = None if sent else 'wall_timeout: 进度说明未送达'
        except LeaseError:
            raise
        except Exception as exc:
            logger.exception('wall cut notice failed for turn %s', turn)
            error = f'wall_timeout: 进度说明发送异常 {type(exc).__name__}'
        with lease.fence():
            self.store.record_operational_notice(self.key, category='routine_housekeeping',
                message=f'任务 {turn} 超过 {minutes} 分钟上限，已先回进度说明并结束本轮'[:1000])
            self.store.finish_turn(turn, status='interrupted', sent_text=text if sent else None,
                                   error=error or 'wall_timeout')
        return 'interrupted'

    def _deliver_result(self, chat, result, turn, payload, asked, writer, private, *, lease):
        self.unaccepted_notified = False
        from backend.core.messaging.wechat_reply_policy import extract_operational_notes
        from backend.core.messaging.wechat_media_delivery import extract_quote_directive, find_quote_targets
        text, notes = extract_operational_notes(result.text)
        with lease.fence():
            for note in notes:
                self.store.record_operational_notice(self.key, **note)
        if payload.get('goal_round'):
            text, outcome = goals.consume_outcome(text)
            if outcome and outcome.get('done'):
                self.store.finish_goal(self.key, status='done', reason='model_done')
            elif outcome and outcome.get('next'):
                self.store.set_goal_next(self.key, outcome['next'])
        text, quote_text, text_error = output.extract_quote_text(text)
        text, quote_id, quote_error = extract_quote_directive(text)
        silent = text.strip() == 'CODECLAW_SILENT'
        quote_error = quote_error or text_error or ('只能指定一个引用目标' if quote_text and quote_id is not None else None)
        explicit_quote = quote_id is not None or quote_text is not None or quote_error is not None
        # The replay anchor preserves message identity. Quoting that anchor
        # is optional; a bare @ or a non-text message can still get a reply.
        manual_anchor = (payload.get('manual_local_id')
                         if not explicit_quote and not payload.get('goal_round') else None)
        if not silent and manual_anchor:
            quote_id = manual_anchor
        if not silent and (quote_id is not None or quote_text) and quote_error is None:
            try:
                query = {'text': quote_text, 'exclude_local_ids': [int(m['local_id']) for m in asked
                         if str(m.get('local_id', '')).isdigit()]} if quote_text else {'local_id': quote_id}
                found = find_quote_targets(chat['chat_id'], sender_account_id=chat['account_id'], **query)
                if found['status'] != 'found':
                    quote_error = found.get('reason') or found['status']
                    if found['status'] == 'ambiguous':
                        quote_error = '找到多条匹配消息，请指定消息ID：' + '；'.join(
                            f"{m['local_id']} {m.get('text', '')[:50]}" for m in found.get('candidates', []))
                elif quote_text:
                    quote_id = found['target']['local_id']
            except Exception as exc:
                quote_error = str(exc)[:120]
        if not silent and quote_error:
            with lease.fence():
                self.store.record_operational_notice(self.key, category='routine_housekeeping',
                    message=f'任务 {turn} 未附引用：{quote_error}'[:600])
            quote_id = None
        body, items = attachments.split_attachments('' if silent else text)
        items = attachments.guard_paths(items, cwd=payload.get('delivery_cwd', chat['cwd']), writer=writer,
                                        session_id=result.session_id)
        rendered = output.render_reply(body, limit=chat['summary_limit'], question=payload['text'],
                                       summarize=self.summarize, rewrite=chat.get('qwen_rewrite', True)) \
            if body else {'mode': 'raw', 'text': ''}
        # 群里回复较早的问题：之后有别人发言时首段引用它（是否引用由 quote_sender 在发送时判断）
        target = max((m for m in asked if str(m.get('local_id') or '').isdigit()),
                     key=lambda m: m['seq'], default=None) \
            if not private and not payload.get('goal_round') else None
        parts = output.split_wechat_text(rendered['text'], output.FULL_PART_CHARS) if rendered['text'] else []
        sent = all(self._send(chat, part, kind='reply', turn=turn,
                              quote_local_id=(quote_id if explicit_quote or manual_anchor else int(target['local_id']) if target else None)
                                  if index == 0 else None, quote_required=explicit_quote and quote_id is not None,
                              lease=lease)
                   for index, part in enumerate(parts))
        uncertain = not sent and bool(self.store.uncertain_sends(self.key))
        with lease.fence():
            send_ids = ([self.store.begin_send(self.key, item['path'], kind=item['kind'], turn_id=turn)
                         for item in items] if sent else [])
            self.store.finish_turn(turn, status='replied' if sent else 'failed', raw_text=body,
                                   sent_text=rendered['text'], summarized=rendered['mode'] == 'summary',
                                   error=None if sent else '发送结果不确定，未自动重发' if uncertain
                                   else '发送未完成，失败分段已确认未发出')
        return ('replied' if sent else 'uncertain' if uncertain else 'failed',
                (items, send_ids) if send_ids else None)


    def _submit_attachments(self, chat: dict, items: list[dict], send_ids: list[int], turn: int):
        # Intent is already durable. Start only after the text delivery lease
        # has been released, including when the executor runs inline.
        if self.attachment_executor is None:
            from concurrent.futures import ThreadPoolExecutor
            self.attachment_executor = ThreadPoolExecutor(max_workers=1,
                                                          thread_name_prefix='wechat-direct-attach-' + self.key)
        def deliver():
            from backend.core.messaging.wechat_direct.control import chat_resource
            from backend.core.messaging.wechat_vision.operation import OperationSignal
            resource = chat_resource('delivery', chat)
            try:
                with hold_resource(resource, 'wechat-direct-attachments', stop_event=self.stop_event) as lease:
                    attachments.deliver(self.store, self.key, chat, items, turn_id=turn, send_ids=send_ids,
                        attachment_sender=self.attachment_sender, stop_event=OperationSignal(self.stop_event, lease.check),
                        notify=lambda text: self._attachment_notice(chat, text, turn, lease=lease),
                        lease=lease, **self.attachment_options)
            except Exception as exc:
                # 异步线程的异常也必须可见；不清楚是否已提交时不自动重发。
                logger.exception('wechat direct attachment batch failed for turn %s', turn)
                with hold_resource(resource, 'wechat-attachment-reconcile') as recovery:
                    with recovery.fence():
                        for row in self.store.sends(turn):
                            if row['id'] in send_ids and row['status'] == 'sending':
                                self.store.finish_send(row['id'], 'uncertain', {'error': str(exc)[:500]})
                        self.store.record_operational_notice(self.key, category='routine_housekeeping',
                            message=f'附件批次异常 turn={turn}: {type(exc).__name__}: {exc}'[:1000])
        try:
            self.attachment_executor.submit(deliver)
        except Exception:
            for send_id in send_ids:
                self.store.finish_send(send_id, 'failed', {'error': '附件发送队列未接收'})
            logger.exception('wechat direct attachment queue rejected turn %s', turn)

    # ---- 唤醒 ----
    def _recover_deferred_wake(self, chat: dict, cursor: int):
        """Recover candidates passed by a later hard mention, one per poll.

        Judge with the original context, but re-read current inbox identity so
        withdrawn messages and newly recognized commands cannot be resurrected.
        The ordinary preparation and delivery gates handle a yes result.
        """
        epoch = self.wake_epoch
        if follow_minutes(chat) <= 0:
            if self.store.deferred_wakes(self.key):
                self.store.discard_deferred_wakes(self.key)
            self.wake_retry_after.clear()
            return
        if self.monotonic() < self.wake_judge_retry_at:
            return
        pending = self.store.deferred_wakes(self.key, through=cursor)
        if not pending:
            return
        new_events, new_commands = self.read_events(chat['account_id'], chat['chat_id'], cursor)
        accepted = self.store.manually_accepted_seqs(self.key, cursor)
        new_events = [event for event in new_events if event['seq'] not in accepted]
        if compose.triggers(new_events, chat, new_commands, frozenset(self.implicit)):
            return  # An old classifier timeout must not delay a new explicit request.
        candidate = pending[0]
        seq = candidate['seq']
        events, commands = self.read_events(chat['account_id'], chat['chat_id'], seq - 1)
        event = next((e for e in events if e['seq'] == seq), None)
        hook = {'account_id': chat['account_id'], 'mention_aliases': [chat['bot_name'], *chat.get('aliases', [])]}
        if (event is None or not compose.is_conversational(event, chat, commands)
                or compose.addresses_other(event, hook) or attachment_kind(event)):
            self.store.resolve_deferred_wake(self.key, seq)
            return
        yes = wake.ask(self.wake_judge, bot_name=candidate['bot_name'], last_reply=candidate['last_reply'],
                       recent=candidate['recent'], message=compose.render_event(event, []))
        with self.wake_lock:
            if self.wake_epoch != epoch:
                return
            if yes is None:
                self.wake_judge_retry_at = self.monotonic() + wake.WAKE_RETRY_SECONDS
                return
            self.store.resolve_deferred_wake(self.key, seq, event=event if yes else None)
            self.wake_retry_after.pop(seq, None)

    def _judge_wake(self, chat: dict, events: list[dict], commands, cursor: int):
        """按消息顺序更新唤醒：真 @ 计满；唤醒期间的其他群消息问 qwen，判「是」的并入触发。"""
        epoch = self.wake_epoch
        self.judged = {seq: v for seq, v in self.judged.items() if seq > cursor}
        self.wake_retry_after = {seq: at for seq, at in self.wake_retry_after.items() if seq > cursor}
        self.implicit = {seq for seq in self.implicit if seq > cursor}
        self.private_like = compose.is_private_like(chat, events)
        minutes = follow_minutes(chat)
        if self.private_like:
            return  # 私聊、两人群每条都触发，不需要唤醒
        hook = {'account_id': chat['account_id'], 'mention_aliases': [chat['bot_name'], *chat.get('aliases', [])]}
        context = WakeContext(self, chat, events, commands, cursor)
        deferred = {item['seq']: item for item in self.store.deferred_wakes(self.key)}
        def defer(event):
            previous = self.store.last_visible_reply(self.key) or {}
            latest = self.store.latest_turn(self.key)
            if latest and latest['status'] == 'failed' and int(latest['id']) > int(previous.get('id') or 0):
                # A material failure may have no visible group reply. Anchor the
                # followup to that turn so its original attachments are replayed.
                previous = {'id': latest['id'], 'sent_text': str(latest.get('error') or '')}
            last = previous.get('sent_text') or ''
            recent = context.before(event['seq'], last_reply=last)
            with self.wake_lock:
                if self.wake_epoch == epoch:
                    self.store.defer_wake(self.key, event['seq'], bot_name=chat['bot_name'], last_reply=last,
                                          recent=recent, source_turn_id=previous.get('id'))
        # 明确点名不等待之前的候选；窗口内的候选独立落盘，稍后判断。
        # 窗口外旧背景和明确对别人说话的消息不获得恢复资格。
        first_hard = min((e['seq'] for e in events if compose.is_conversational(e, chat, commands)
                          and (compose.is_self_request(e, chat) or compose.is_hard(e, hook))), default=None)
        for event in events:
            if not compose.is_conversational(event, chat, commands) or event['seq'] in self.judged:
                continue
            at = float(event.get('timestamp') or 0)
            if compose.is_self_request(event, chat) or compose.is_hard(event, hook):
                self.judged[event['seq']] = True
                self.store.resolve_deferred_wake(self.key, event['seq'])
                self.wake.touch(at, minutes)
            elif minutes <= 0 or not self.wake.awake(at) or compose.addresses_other(event, hook) or attachment_kind(event):
                # Bare media stays in the inbox for the next request; the
                # follow classifier only decides whether a person is speaking to us.
                self.judged[event['seq']] = False
                self.store.resolve_deferred_wake(self.key, event['seq'])
            elif first_hard is not None and event['seq'] < first_hard:
                defer(event)
                continue  # Same-batch followups survive without delaying the hard request.
            else:
                if self.monotonic() < self.wake_judge_retry_at:
                    self.wake_retry_after.setdefault(event['seq'], self.wake_judge_retry_at)
                    defer(event)
                    continue
                if self.monotonic() < self.wake_retry_after.get(event['seq'], 0):
                    continue
                saved = deferred.get(event['seq'])
                last = saved['last_reply'] if saved else ((self.store.last_visible_reply(self.key) or {}).get('sent_text') or '')
                yes = wake.ask(self.wake_judge, bot_name=saved['bot_name'] if saved else chat['bot_name'], last_reply=last,
                               recent=saved['recent'] if saved else context.before(event['seq'], last_reply=last),
                               message=compose.render_event(event, []))
                with self.wake_lock:
                    if self.wake_epoch != epoch:
                        return
                    if yes is None:
                        self.wake_judge_retry_at = self.monotonic() + wake.WAKE_RETRY_SECONDS
                        self.wake_retry_after[event['seq']] = self.wake_judge_retry_at
                        defer(event)
                        continue
                    self.store.resolve_deferred_wake(self.key, event['seq'])
                    self.wake_retry_after.pop(event['seq'], None)
                    self.judged[event['seq']] = yes
                    if yes:
                        self.implicit.add(event['seq'])
                        self.wake.touch(at, minutes)
        self.store.set_follow_until(self.key, self.wake.until)

    def touch_wake(self, at: float | None = None):
        """机器人发出回复（含 /btw）：重新计满唤醒。"""
        chat = self.load_chat(self.key) or {}
        self.wake.touch(self.clock() if at is None else at, follow_minutes(chat))
        self.store.set_follow_until(self.key, self.wake.until)

    def reset_wake(self, minutes: int):
        """/bot wake 改时长：0 立即关闭；正在唤醒中则从现在起按新值计满；未唤醒的不变（等下一次 @）。"""
        with self.wake_lock:
            self.wake_epoch += 1
            now = self.clock()
            if minutes <= 0:
                self.wake.until = 0.0
                self.store.discard_wake_recovery(self.key)
                self.wake_retry_after.clear()
                self.judged.clear()
                self.implicit.clear()
            elif self.wake.awake(now):
                self.wake.until = now + minutes * 60
            self.store.set_follow_until(self.key, self.wake.until)

    def wake_status(self, chat: dict) -> dict | None:
        """/status 用；私聊和两人群返回 None（不显示）。"""
        if chat.get('kind') == 'private' or self.private_like:
            return None
        return self.wake.status(self.clock(), follow_minutes(chat))

    def relay_for(self, chat: dict):
        return select_relay(self.relay, chat)

    def cancel(self) -> bool:
        """Stop the current task, including original preparation; never cancel another task's GUI."""
        with self.attempt_lock:
            attempt = self.attempt
            if attempt is None or attempt.phase == 'finishing':
                return False
            attempt.owner_cancelled = True
            attempt.stop.set()
        self._persist_cancellation(attempt)
        self._stop_attempt_resources(attempt)
        return True

    def runtime_status(self) -> dict | None:
        """/status 用：本轮已跑秒数、距最后事件秒数、续流 n/3、第几代、最新进展；空闲时为 None。"""
        runtime = self.runtime
        if runtime is None:
            if self.preparation:
                elapsed = max(0, self.monotonic() - self.preparation['started'])
                return {'phase': 'preparing', 'elapsed_seconds': elapsed,
                        'wait_seconds': self.preparation['wait_seconds'],
                        'latest': '正在定位消息并下载附件原件'}
            pending_count = max(len(self.wake_retry_after), self.store.deferred_wake_status(self.key)['count'])
            if pending_count:
                return {'phase': 'judging', 'elapsed_seconds': 0,
                        'judge_unavailable': self.monotonic() < self.wake_judge_retry_at,
                        'pending_count': pending_count,
                        'wait_seconds': max(0, self.wake_judge_retry_at - self.monotonic()),
                        'latest': (f'唤醒判断服务暂不可用，{pending_count} 条候选消息等待重试'
                                   if self.monotonic() < self.wake_judge_retry_at
                                   else f'{pending_count} 条候选消息等待唤醒判断')}
            return None
        now = self.clock()
        return {'turn_id': runtime['turn_id'], 'session_id': runtime['session_id'],
                'elapsed_seconds': now - runtime['started'], 'idle_seconds': now - runtime['last_event_at'],
                'relays': runtime['relays'], 'max_relays': 3,
                'generation': runtime['generation'], 'latest': runtime['latest']}

    def _attachment_notice(self, chat: dict, text: str, turn: int | None, *, lease=None) -> bool:
        """附件失败提示：私聊就地发；群里不发，改发私聊（仍记 sends kind=notice）。"""
        if not attachments.is_group_chat(chat['chat_id']):
            return self._send(chat, text, kind='notice', turn=turn, lease=lease)
        from backend.core.messaging.wechat_agent import OWNER_ACCOUNT
        owner = {**chat, 'chat_id': OWNER_ACCOUNT}
        return self._send(owner, attachments.owner_notice(chat.get('title') or chat['chat_id'], text,
                                                          retry=attachments.OWNER_RETRY_NOTE), kind='notice', turn=turn, lease=lease)

    def _send(self, chat: dict, text: str, *, kind: str, turn: int | None, quote_local_id: int | None = None,
              quote_required: bool = False, lease=None) -> bool:
        """sending → sent | uncertain；uncertain 不自动重发。

        给了 ``quote_local_id`` 时先走 quote_sender：不需要引用或确定未发出时退回普通发送，可能已发出则记 uncertain。
        """
        from backend.core.messaging.wechat_vision.operation import OperationSignal
        fence = lease.fence if lease else nullcontext
        stop = OperationSignal(self.stop_event, lease.check) if lease else self.stop_event
        with fence():
            send_id = self.store.begin_send(self.key, text, kind=kind, turn_id=turn)
        try:
            if lease:
                lease.check()
            result = None
            if quote_local_id is not None and (self.quote_sender is not None or quote_required):
                from backend.core.messaging.wechat_delivery import send_quoted_part
                sender = self.quote_sender
                if quote_required:
                    from backend.core.messaging.wechat_media_delivery import explicit_quote_sender
                    sender = explicit_quote_sender(lambda chat_id, body, **kw: self.sender(kw['sender_account_id'], chat_id, body))
                result = send_quoted_part(sender, chat, quote_local_id, text, stop, required=quote_required)
            if result is None:
                if lease:
                    lease.check()
                result = self.sender(chat['account_id'], chat['chat_id'], text)
            from backend.core.messaging.wechat_delivery_receipts import reject_negative_receipt
            reject_negative_receipt(result)
        except Exception as exc:
            committed = getattr(exc, 'committed', None)
            with fence():
                self.store.finish_send(send_id, 'failed' if committed is False else 'uncertain',
                                   {'error': f'{type(exc).__name__}: {exc}'[:500], 'committed': committed,
                                    **({'receipt': exc.receipt} if isinstance(getattr(exc, 'receipt', None), dict) else {}),
                                    **({'diagnostics': exc.diagnostics} if isinstance(getattr(exc, 'diagnostics', None), dict) else {})})
            return False
        ok = not (isinstance(result, dict) and result.get('ok') is False)
        with fence():
            self.store.finish_send(send_id, 'sent' if ok else 'uncertain', result)
            if ok and kind == 'reply':
                self.touch_wake()
        if lease and ok:
            lease.progress()
        return ok


class ActiveTask:
    """一个激活任务拥有一条引导流，微信消息不是模型任务或回复的计数单位。

    参与者在执行中发来的补充直接进入当前任务；其他成员仍核验对话归属。
    take/admitted/release 适配运行时的原生 steer 契约。未被运行时接收的引导保留在
    持久 inbox，由本任务收敛阶段继续领取；只有明确新任务边界才留给下一任务。
    """

    def __init__(self, worker, chat: dict, turn: int, through: int, private: bool, *, writer: bool = False,
                 participants=(), lease=None, material_seqs=()):
        self.worker, self.chat, self.turn, self.private = worker, chat, turn, private
        self.through = through
        self.writer = writer
        self.lease = lease
        self.participants = set(participants)
        self.material_seqs = set(material_seqs)
        self.waiting_for_resources = False
        self.material_error = None
        self.resource_wait_started = None
        self.input_images: dict[str, list[str]] = {}
        self.outstanding: dict[str, tuple[list[dict], list[dict], int]] = {}
        self.admitted_messages: list[dict] = []
        self.admitted_questions: list[dict] = []
        self.admitted_texts: list[str] = []
        self.first_seen_at = self.last_changed_at = None
        self.newest = 0

    def take(self, *, flush: bool = False, include_images: bool = False) -> str | None:
        if self.lease:
            self.lease.check()
        self.waiting_for_resources = False
        if self.outstanding or self.material_error or (self.worker.turn_stop and self.worker.turn_stop.is_set()):
            return None
        w, chat = self.worker, self.chat
        events, commands = w.read_events(chat['account_id'], chat['chat_id'], self.through)
        manually_accepted = w.store.manually_accepted_seqs(w.key, self.through) if events else set()
        events = [e for e in events if e['seq'] not in manually_accepted]
        events = [e for e in events if e['seq'] > self.through]
        if not events:
            return None
        hook = {'account_id': chat['account_id'], 'mention_aliases': [chat['bot_name'], *chat.get('aliases', [])]}
        for event in events:
            if (compose.is_conversational(event, chat, commands)
                    and event.get('sender_id') in self.participants and not compose.addresses_other(event, hook)):
                w.judged[event['seq']] = True
                w.implicit.add(event['seq'])
        w._judge_wake(chat, events, commands, self.through)
        if not compose.triggers(events, chat, commands, frozenset(w.implicit)):
            return None  # 没有在跟机器人说话的新消息
        now = w.monotonic()
        newest = max(e['seq'] for e in events)
        if self.first_seen_at is None:
            self.first_seen_at = self.last_changed_at = now
        elif newest > self.newest:
            self.last_changed_at = now
        self.newest = newest
        if not flush and not compose.submit_due(first_trigger_at=self.first_seen_at,
                last_message_at=self.last_changed_at, now=now, debounce_seconds=chat['debounce_seconds']):
            return None
        # 引导按到达顺序分批领取；不能像历史背景那样只留最近 N 条并跳过中间内容。
        batch = events[:compose.SUBMIT_LIMIT]
        through = max(e['seq'] for e in batch)
        selected = [e for e in batch if compose.is_conversational(e, chat, commands)]
        if w.attempt:
            selected = w.attempt.tag(selected)
        if w.turn_stop and w.turn_stop.is_set():
            return None
        selected = w._enrich_materials(selected, chat, private=self.private, implicit=frozenset(w.implicit),
                                       delivered=self.material_seqs)
        if w.turn_stop and w.turn_stop.is_set():
            return None
        if not selected:
            return None
        implicit = frozenset(w.implicit)
        questions = compose.triggers(selected, chat, commands, implicit)
        if not questions:
            return None
        if w.attempt:
            w.attempt.pending_messages = selected
            w.attempt.pending_request_seqs = [m['seq'] for m in questions]
            w.attempt.pending_through = through
        if attachments_loading(selected):
            if self.resource_wait_started is None:
                self.resource_wait_started = w.monotonic()
            wait = max(w.attachment_wait, w.file_wait) if any(
                (m.get('attachments') or {}).get('kind') == 'file'
                for m in material_messages(selected)) else w.attachment_wait
            if w.monotonic() - self.resource_wait_started < wait:
                self.waiting_for_resources = include_images
                return None
            if w.attempt:
                w._stop_attempt_resources(w.attempt)
            selected = [_give_up_loading(m, chat, w.thumbnail_lookup or attachments.cached_thumbnail, wait)
                        for m in selected]
        if failure := required_material_error(selected, questions):
            self.material_error = failure
            # 工程已接收并判定阻塞；不将缺失材料交给模型，也不让同一失败反复接单。
            if self._admit(selected, questions, through, '[工程材料阻塞] ' + failure):
                self.through = through
            return None
        focus = compose.focus_seq(selected, chat, private=self.private, implicit=implicit)
        payload = compose.format_submission(selected, chat, private=self.private, focus=focus)
        if payload['images'] and not include_images:
            return None  # 文本 steer 不支持图片，保留到本任务的多模态续接。
        payload['text'] += group_invites.invitation_context(chat, questions)
        text = ('（当前任务尚未交付；以下新内容作为引导合并处理，不逐条确认或分别交付。'
                '无关闲聊仅作背景，不能因此丢弃待交付结果；按最新有效要求统一回复。）\n' + payload['text'])
        self.outstanding[text] = (selected, questions, through)
        self.input_images[text] = payload['images']
        return text

    def images_for(self, text: str) -> list[str]:
        return self.input_images.get(text, [])

    def admitted(self, text: str):
        selected, questions, through = self.outstanding.pop(text)
        if self._admit(selected, questions, through, text):
            if self.worker.attempt:
                self.worker.attempt.pending_messages = []
            self.through = through
            self.admitted_messages.extend(selected)
            self.material_seqs.update(m['seq'] for m in selected if not m.get('_material_background'))
            self.admitted_questions.extend(questions)
            self.admitted_texts.append(text)
            self.first_seen_at = self.last_changed_at = None
            self.resource_wait_started = None
            self.participants.update(m['sender_id'] for m in questions)
        self.input_images.pop(text, None)

    def _admit(self, selected, questions, through, text):
        with self.lease.fence() if self.lease else nullcontext():
            return self.worker.store.steer_turn(self.turn, seqs=[m['seq'] for m in selected], through_seq=through,
                                                prompt=text, request_seqs=[m['seq'] for m in questions])

    def release(self):
        self.outstanding.clear()
        self.input_images.clear()


TurnSupplements = ActiveTask  # 兼容既有运行时适配与调用方；任务生命周期由 ActiveTask 负责。


def follow_minutes(chat: dict) -> int:
    """跟聊档的跟聊时长；点名/全收不维持唤醒窗口（0）。"""
    from backend.core.messaging.wechat_trigger import trigger_settings
    mode, minutes = trigger_settings(chat)
    return minutes if mode == 'follow' else 0


PROGRESS_SNIPPET = 60
def _snippet(text) -> str:
    text = ' '.join(str(text or '').split())
    return text[:PROGRESS_SNIPPET] + ('…' if len(text) > PROGRESS_SNIPPET else '')


def _file_name(path) -> str:
    return Path(str(path or '')).name or '文件'


def progress_text(event: dict) -> str:
    """最近进展的一句话（Codex item 事件）；无可说时返回空串。"""
    if event.get('type') in {'item.started', 'item.completed'}:  # cx
        item = event.get('item') or {}
        kind = item.get('type')
        if kind == 'command_execution':
            return f"正在运行命令 {_snippet(item.get('command'))}"
        if kind == 'file_change':
            changes = item.get('changes') or [{}]
            return f"正在修改 {_file_name(changes[0].get('path'))}"
        if kind == 'agent_message' and str(item.get('text') or '').strip():
            return f"正在写：{_snippet(item['text'])}"
        if kind == 'web_search':
            return '正在查资料'
        if kind == 'collab_tool_call':
            return '正在派子任务'
        if kind == 'mcp_tool_call':
            return f"正在使用工具 {item.get('tool') or item.get('server') or '未知'}"
    return ''


def progress_notice_text(latest: str = '') -> str:
    """把运行时的最近进展翻成一句用户可读的中途回报，不暴露命令和内部日志。"""
    latest = str(latest or '')
    for prefix, text in (
        ('正在运行命令', '正在执行处理，稍等。'),
        ('正在修改', '正在整理文件，稍等。'),
        ('正在查资料', '正在查资料，稍等。'),
        ('正在派子任务', '正在并行处理，稍等。'),
        ('正在写：', '正在整理结果，稍等。'),
        ('正在使用工具', '正在处理，稍等。'),
    ):
        if latest.startswith(prefix):
            return text
    return '还在处理中，稍等。'


class WakeContext:
    """唤醒判断用的「这条消息之前真实的最近 5 条群聊」：不论在游标前后，不够就从 inbox 往前补。

    含机器人自己的消息（与单独给出的上一条回复重复的去掉）；不含工程命令（/btw 等）和系统消息。
    游标之前的消息只在确实要问 qwen 时才读，按 seq 窗口逐步扩大。
    """
    WINDOWS = (200, 2000, 20000, None)
    LIMIT = 5

    def __init__(self, worker, chat, events, commands, cursor):
        self.worker, self.chat, self.cursor = worker, chat, cursor
        self.events, self.commands = list(events), set(commands)
        self.older: list[dict] | None = None

    def _eligible(self, event: dict, commands) -> bool:
        return (event.get('chat_id') == self.chat['chat_id'] and bool(event.get('sender_id'))
                and event.get('seq') not in commands and str(event.get('message_type')) not in compose.SYSTEM_TYPES
                and not attachment_kind(event))

    def _load_older(self):
        self.older = []
        if self.cursor <= 0:
            return
        for window in self.WINDOWS:
            after = 0 if window is None else max(0, self.cursor - window)
            rows, commands = self.worker.read_events(self.chat['account_id'], self.chat['chat_id'], after)
            older = [e for e in rows if e['seq'] <= self.cursor and self._eligible(e, commands)]
            self.older = older
            if len(older) >= self.LIMIT or after == 0:
                return

    def before(self, seq: int, *, last_reply: str = '') -> list[str]:
        def lines(pool):
            out = []
            for event in pool:
                text = compose.render_event(event, [])
                if event.get('sender_id') == self.chat['account_id'] and last_reply and \
                        (text.strip() == last_reply.strip() or last_reply.startswith(text.strip()[:200])):
                    continue  # 机器人上一条回复已单独给出
                out.append(f"{compose.speaker(event, self.chat)}：{text}")
            return out
        recent = [e for e in self.events if e['seq'] < seq and self._eligible(e, self.commands)]
        picked = lines(recent)
        if len(picked) < self.LIMIT:
            if self.older is None:
                self._load_older()
            picked = lines(self.older or []) + picked
        return picked[-self.LIMIT:]


def _give_up_loading(message: dict, chat: dict, thumbnail_lookup, wait: float) -> dict:
    if message.get('related_sources'):
        message = {**message, 'related_sources': [_give_up_loading(m, chat, thumbnail_lookup, wait)
                                                 for m in message['related_sources']]}
    if source := message.get('quoted_source'):
        message = {**message, 'quoted_source': _give_up_loading(source, chat, thumbnail_lookup, wait)}
    state = message.get('attachments') or {}
    if state.get('status') != 'loading':
        return message
    failed = {**state, 'status': 'failed', 'error': f'等待超过 {wait:.0f} 秒', 'instruction': ATTACHMENT_INSTRUCTIONS['failed']}
    if state.get('kind') == 'image' and str(message.get('local_id') or '').isdigit():
        thumb = thumbnail_lookup(chat['account_id'], chat['chat_id'], int(message['local_id']))
        if thumb:
            failed['thumbnail'] = thumb
    return {**message, 'attachments': failed}

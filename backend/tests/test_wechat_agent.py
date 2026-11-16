"""Deterministic delivery/routing contracts; real AI and WeChat verified separately."""
from datetime import datetime
import json
import threading
import time

import pytest

from backend.core.messaging.wechat_agent import WechatAgentService, ATTENDANCE_ACCOUNT
from backend.core.messaging.wechat_wake_policy import is_hard
from backend.core.messaging.wechat_agent_store import AgentStore, SHANGHAI
from pyxllib.autogui.wechat_updates import mention_ids, committed_wal_frames


HOOK = {"key": "test", "account_id": ATTENDANCE_ACCOUNT, "chat_id": "123@chatroom", "mention_aliases": ["考勤返款"]}


def message(seq, text="问题", *, sender="user", mentions=None):
    return {"message_id": f"123@chatroom:{seq}", "chat_id": HOOK["chat_id"], "sender_id": sender,
            "timestamp": time.time(), "text": text, "mentions": mentions or []}


def ingest(store, *messages):
    return store.ingest(ATTENDANCE_ACCOUNT, {"cursor": {"n": len(messages)}, "events": list(messages)})


@pytest.fixture
def store(tmp_path):
    value = AgentStore(tmp_path / "events.sqlite")
    value.ensure_hook(**{k: HOOK[k] for k in ("key", "account_id", "chat_id")})
    return value


def test_replay_cursor_and_task_progress_are_atomic_and_recoverable(store):
    event = message(1)
    assert ingest(store, event) == 1
    assert ingest(store, event) == 0
    assert len(store.messages("test")) == 1
    store.update_hook("test", status="running", turn_id="old-turn")
    recovered = AgentStore(store.path)
    recovered.recover()
    assert recovered.hook("test")["status"] == "idle"
    assert recovered.hook("test")["consumed_seq"] == 0
    assert recovered.get_meta("cursor:" + ATTENDANCE_ACCOUNT) == {"n": 1}


def test_listener_partial_sweep_disconnect_resumes_durable_page_without_baseline(store):
    from backend.core.messaging.wechat_agent import refresh_account_events
    seen = []
    class InterruptedSource:
        def poll_updates(self, cursor):
            seen.append(cursor)
            if cursor is None:
                return {'cursor': {'n': 1}, 'events': [message(1)], 'has_more': True}
            raise OSError('account temporarily unavailable')
    with pytest.raises(OSError, match='temporarily unavailable'):
        refresh_account_events(store, ATTENDANCE_ACCOUNT, InterruptedSource())
    assert seen == [None, {'n': 1}]
    assert store.get_meta('cursor:' + ATTENDANCE_ACCOUNT) == {'n': 1}
    resumed = AgentStore(store.path)
    class RecoveredSource:
        def poll_updates(self, cursor):
            seen.append(cursor)
            # Repeated source rows cannot duplicate an inbox event; the new
            # attachment and its follow-up still arrive after a process reload.
            return {'cursor': {'n': 3}, 'has_more': False, 'events': [message(1),
                {**message(2, 'file card'), 'message_type': 49},
                message(3, '@机器人 读一下刚才的文件', mentions=[ATTENDANCE_ACCOUNT])]}
    assert refresh_account_events(resumed, ATTENDANCE_ACCOUNT, RecoveredSource()) == 2
    assert seen[-1] == {'n': 1}
    assert resumed.get_meta('cursor:' + ATTENDANCE_ACCOUNT) == {'n': 3}
    rows = resumed.messages('test')
    assert [row['message_id'] for row in rows] == ['123@chatroom:1', '123@chatroom:2', '123@chatroom:3']


def test_live_registry_admission_does_not_wait_for_other_group(store, monkeypatch):
    from types import SimpleNamespace
    from backend.core.messaging import wechat_agent as agent
    from backend.core.messaging.wechat_direct import runtime
    svc = WechatAgentService({'accounts': [ATTENDANCE_ACCOUNT], 'hooks': []}, store=store,
                            source_factory=lambda _: object())
    active_thread = object()
    svc.owner_lock = object()
    svc.workers = [active_thread]
    calls = []
    monkeypatch.setattr(agent, 'refresh_account_events', lambda *a, **kw: 0)
    monkeypatch.setattr(runtime, 'ensure_direct_runtime',
                        lambda service: SimpleNamespace(sync=lambda: calls.append(service)))
    svc.poll_once()
    assert calls == [svc]
    assert svc.workers == [active_thread]
    assert not svc.stop_event.is_set()


def test_registry_failure_does_not_stop_listener(store, monkeypatch):
    from backend.core.messaging import wechat_agent as agent
    from backend.core.messaging.wechat_direct import runtime
    svc = WechatAgentService({'accounts': [ATTENDANCE_ACCOUNT], 'hooks': []}, store=store,
                            source_factory=lambda _: object())
    svc.owner_lock, svc.workers = object(), [object()]
    monkeypatch.setattr(agent, 'refresh_account_events', lambda *a, **kw: 0)
    def fail(service):
        raise ValueError('invalid new registry')
    monkeypatch.setattr(runtime, 'ensure_direct_runtime', fail)
    svc.poll_once()
    assert svc.last_error is None
    assert store.get_meta('direct_registry_error')['error'] == 'invalid new registry'


def test_initial_runtime_is_published_before_registry_listener_starts(store, monkeypatch):
    from types import SimpleNamespace
    from backend.core.messaging import wechat_agent as agent
    from backend.core.messaging.wechat_direct import runtime
    svc = WechatAgentService({'accounts': [ATTENDANCE_ACCOUNT], 'hooks': []}, store=store)
    direct = SimpleNamespace()
    monkeypatch.setattr(svc, 'poll_once', lambda: None)
    monkeypatch.setattr(runtime, 'start_direct_runtime', lambda service: direct)
    class Thread:
        def __init__(self, **kwargs):
            self.name = kwargs['name']
        def start(self):
            assert svc.direct is direct
    monkeypatch.setattr(agent.threading, 'Thread', Thread)
    try:
        svc.start()
        assert len(svc.workers) == 3
    finally:
        if svc.storage_anchor:
            svc.storage_anchor.close()
        if svc.owner_lock:
            svc.owner_lock.release()


def test_reply_rejects_unseen_message_and_ignores_self_echo(store):
    ingest(store, message(1))
    ingest(store, message(2, "补充"))
    assert store.reserve_reply("test", 1, "旧回复") is None
    ingest(store, message(3, "自己的回声", sender=ATTENDANCE_ACCOUNT))
    reply = store.reserve_reply("test", 2, "新回复")
    assert reply
    store.finish_reply(reply, "sent", {"ok": True})
    assert store.reserve_reply("test", 2, "重复") is None
    assert store.hook("test")["consumed_seq"] == 2
    assert store.messages("test", 2) == []


def test_crash_during_send_is_uncertain_never_blindly_replayed(store):
    ingest(store, message(1))
    assert store.reserve_reply("test", 1, "回复")
    store.recover()
    assert store.hook("test")["status"] == "uncertain"
    assert store.reserve_reply("test", 1, "回复") is None
    assert store.status()["outbox"][0]["status"] == "uncertain"


def test_explicit_delivery_reconciliation_can_release_confirmed_unsent_reply(store):
    ingest(store, message(1))
    reply_id = store.reserve_reply("test", 1, "回复")
    store.finish_reply(reply_id, "uncertain", {"error": "timeout"})
    with pytest.raises(ValueError, match="evidence"):
        store.reconcile_reply(reply_id, sent=False, evidence="")
    store.reconcile_reply(reply_id, sent=False, evidence="发送提供方确认调用未进入微信发送函数")
    assert store.reserve_reply("test", 1, "复查后的回复") == reply_id




def test_mentions_structured_or_exact_leading_alias_only():
    source = "<msgsource><atuserlist><![CDATA[wxid_a,wxid_b]]></atuserlist></msgsource>"
    assert mention_ids(source) == ["wxid_a", "wxid_b"]
    assert is_hard(message(1, mentions=[ATTENDANCE_ACCOUNT]), HOOK)
    assert is_hard(message(2, "@考勤返款\u2005问题"), HOOK)
    assert not is_hard(message(3, "他们说 @考勤返款 问题"), HOOK)
    assert not is_hard(message(4, "@考勤返款另一个人 问题"), HOOK)
    assert not is_hard(message(5, "@考勤返款 问题", sender=ATTENDANCE_ACCOUNT), HOOK)
    assert mention_ids("<broken>") == []




@pytest.mark.parametrize("thread_id", [None, "existing-thread"])
@pytest.mark.parametrize("alias,expected", [("default", None), ("priority", "fast")])
def test_desktop_tier_is_normalized_only_after_exact_cli_rejection(monkeypatch, thread_id, alias, expected):
    from backend.core.codex.wechat_agent import CodexWechatClient
    client, calls = CodexWechatClient(), []
    monkeypatch.setattr(client, "start", lambda: None)
    def rpc(method, params):
        calls.append((method, json.loads(json.dumps(params))))
        if method == "thread/name/set":
            return {}
        if "service_tier" not in params["config"]:
            raise RuntimeError(f'config.toml:4:16: unknown variant `{alias}`, expected `fast` or `flex`')
        return {"thread": {"id": thread_id or "new-thread"}}
    monkeypatch.setattr(client, "rpc", rpc)
    assert client.open_thread(thread_id, "daily") == (thread_id or "new-thread")
    assert "service_tier" not in calls[0][1]["config"]
    assert calls[1][1]["config"]["service_tier"] == expected
    assert calls[0][0] == ("thread/resume" if thread_id else "thread/start")


def test_unrelated_codex_configuration_error_is_not_silently_overridden(monkeypatch):
    from backend.core.codex.wechat_agent import CodexWechatClient
    client = CodexWechatClient()
    monkeypatch.setattr(client, "start", lambda: None)
    monkeypatch.setattr(client, "rpc", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("model not found")))
    with pytest.raises(RuntimeError, match="model not found"):
        client.open_thread(None, "daily")


def test_archived_configured_thread_is_unarchived_then_resumed_in_place(monkeypatch):
    from backend.core.codex.wechat_agent import CodexWechatClient
    client, calls = CodexWechatClient(), []
    monkeypatch.setattr(client,'start',lambda:None)
    def rpc(method,params):
        calls.append((method,dict(params)))
        if len(calls)==1:
            raise RuntimeError("Codex thread/resume: session old is archived. Run codex unarchive old")
        return {'thread':{'id':'old'}}
    monkeypatch.setattr(client,'rpc',rpc)
    assert client.open_thread('old','群机器人')=='old'
    assert [m for m,_ in calls]==['thread/resume','thread/unarchive','thread/resume']
    assert calls[1][1]=={'threadId':'old'} and calls[0][1]==calls[2][1]


def test_archive_error_for_another_thread_does_not_restore_it(monkeypatch):
    from backend.core.codex.wechat_agent import CodexWechatClient
    client=CodexWechatClient();monkeypatch.setattr(client,'start',lambda:None)
    monkeypatch.setattr(client,'rpc',lambda *a,**k:(_ for _ in ()).throw(RuntimeError('session other is archived.')))
    with pytest.raises(RuntimeError,match='other'):
        client.open_thread('old','群机器人')


def test_desktop_writer_conflict_forks_history_instead_of_retrying_resume(monkeypatch):
    from backend.core.codex.wechat_agent import CodexWechatClient
    client, calls = CodexWechatClient(), []
    monkeypatch.setattr(client, 'start', lambda: None)
    def rpc(method, params):
        calls.append((method, dict(params)))
        if method == 'thread/resume':
            raise RuntimeError("Codex thread/resume: thread old already has an active writer")
        if method == 'thread/read':
            return {'thread': {'status': {'type': 'idle'}, 'turns': [{'status': 'completed'}]}}
        if method == 'thread/fork':
            return {'thread': {'id': 'forked'}}
        return {}
    monkeypatch.setattr(client, 'rpc', rpc)
    assert client.open_thread('old','WeChat',private=True)=='forked'
    assert [c[0] for c in calls]==['thread/resume','thread/read','thread/goal/get','thread/fork','thread/name/set']
    assert calls[3][1]['threadId']=='old'
    assert calls[3][1]['config']==calls[0][1]['config']


@pytest.mark.parametrize('active', [False, True])
def test_schema_recovery_forks_only_after_public_history_proves_idle(monkeypatch, active):
    from backend.core.codex.wechat_agent import CodexWechatClient
    client, calls = CodexWechatClient(), []
    monkeypatch.setattr(client, 'start', lambda: None)
    def rpc(method, params):
        calls.append(method)
        if method == 'thread/read':
            return {'thread': {'status': {'type': 'notLoaded'}, 'turns': [
                {'status': 'inProgress' if active else 'interrupted'}]}}
        if method == 'thread/fork':
            return {'thread': {'id': 'recovered'}}
        return {}
    monkeypatch.setattr(client, 'rpc', rpc)
    if active:
        with pytest.raises(RuntimeError, match='active work'):
            client.open_thread('old', 'WeChat', recover_output_schema=True)
        assert calls == ['thread/goal/get', 'thread/read']
    else:
        assert client.open_thread('old', 'WeChat', recover_output_schema=True) == 'recovered'
        assert calls == ['thread/goal/get', 'thread/read', 'thread/goal/get', 'thread/fork', 'thread/name/set']




















def test_resumed_daily_thread_rereads_default_model_on_every_turn(monkeypatch):
    from backend.core.codex.wechat_agent import CodexWechatClient
    client, turns = CodexWechatClient(), []
    models = iter([("first-default", "medium"), ("changed-default", "high")])
    def rpc(method, params):
        if method == "config/read":
            model, effort = next(models)
            return {"config": {"model": model, "model_reasoning_effort": effort}}
        assert method == "turn/start"
        turns.append(params)
        turn_id = str(len(turns))
        client.events.put({"method": "item/completed", "params": {"threadId": "daily", "item": {
            "type": "agentMessage", "text": json.dumps({"action": "ignore", "text": "", "summary": "", "question_seqs": []})}}})
        client.events.put({"method": "turn/completed", "params": {"threadId": "daily", "turn": {
            "id": turn_id, "status": "completed"}}})
        return {"turn": {"id": turn_id}}
    monkeypatch.setattr(client, "rpc", rpc)
    for _ in range(2):
        client.run("daily", "question", lambda: False, threading.Event(), lambda turn: None)
    assert [turn["threadId"] for turn in turns] == ["daily", "daily"]
    assert [(turn["model"], turn["effort"]) for turn in turns] == [("first-default", "medium"), ("changed-default", "high")]


def test_default_model_failure_never_falls_back(monkeypatch):
    from backend.core.codex.wechat_agent import CodexWechatClient
    client, calls = CodexWechatClient(), []
    def rpc(method, params):
        calls.append(method)
        if method == "config/read":
            return {"config": {"model": "current-default"}}
        raise RuntimeError("current-default not supported")
    monkeypatch.setattr(client, "rpc", rpc)
    with pytest.raises(RuntimeError, match="current-default not supported"):
        client.run("daily", "question", lambda: False, threading.Event(), lambda turn: None)
    assert calls == ["config/read", "turn/start"]


def test_legacy_pinned_model_is_removed_from_saved_configuration(tmp_path, monkeypatch):
    import backend.core.messaging.wechat_agent as module
    monkeypatch.setattr(module, "agent_root", lambda: tmp_path)
    config = {"accounts": [ATTENDANCE_ACCOUNT], "hooks": [], "codex_model": "legacy-model"}
    (tmp_path / "config.json").write_text(json.dumps(config), encoding="utf-8")
    assert "codex_model" not in module.load_config()
    module.save_config(config)
    assert "codex_model" not in json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))





def test_new_hook_baselines_existing_inbox_without_history_replay(store):
    ingest(store, message(1))
    store.ensure_hook("new-subscription", ATTENDANCE_ACCOUNT, HOOK["chat_id"])
    assert store.messages("new-subscription", store.hook("new-subscription")["consumed_seq"]) == []
    ingest(store, message(2))
    assert len(store.messages("new-subscription", store.hook("new-subscription")["consumed_seq"])) == 1


class Source:
    def __init__(self, store, callback=None):
        self.store, self.callback = store, callback
    def poll_updates(self, cursor):
        if self.callback:
            callback, self.callback = self.callback, None
            callback()
        return {"events": [], "cursor": cursor or {"n": 0}}


class CandidateClient:
    def __init__(self, callback=None):
        self.prompts, self.callback = [], callback
    def open_thread(self, thread_id, title):
        return thread_id or "daily-thread"
    def compress_background(self, thread_id, previous_summary, stop_event, **kwargs):
        return "压缩交接：未结问题及已核验结果"
    def run(self, thread_id, prompt, hard_interrupt, stop_event, on_start, **kwargs):
        self.prompts.append(json.loads(prompt))
        on_start("turn")
        if self.callback:
            callback, self.callback = self.callback, None
            callback(hard_interrupt)
        return {"action": "reply", "text": "已纳入补充" if len(self.prompts) > 1 else "初稿", "summary": "未结摘要", "question_seqs": [1]}








def service(store, source=None, sender=None):
    return WechatAgentService({"accounts": [ATTENDANCE_ACCOUNT], "hooks": [HOOK]}, store=store,
                              source_factory=lambda _: source or Source(store), sender=sender)








class PlainClient:
    def __init__(self, text="直接回复"):
        self.text, self.prompts, self.opened = text, [], []
    def open_thread(self, thread_id, title, **kwargs):
        self.opened.append((thread_id, title, kwargs))
        return thread_id or f"private-{len(self.opened)}"
    def background(self, thread_id):
        return "旧会话中的未结问题，仅供参考"
    def compress_background(self, thread_id, previous_summary, stop_event, **kwargs):
        return "压缩交接：旧会话中的未结问题，仅供参考"
    def run(self, thread_id, prompt, hard_interrupt, stop_event, on_start, **kwargs):
        assert kwargs["raw_text"] is True
        self.prompts.append(prompt)
        on_start("private-turn")
        return {"action": "reply", "text": self.text, "summary": self.text, "question_seqs": []}






def test_watchdog_tracks_activity_instead_of_absolute_turn_duration(monkeypatch):
    from backend.core.codex import wechat_agent as transport
    client=transport.CodexWechatClient()
    clock=[0.0]
    monkeypatch.setattr(transport.time,'monotonic',lambda:clock[0])
    monkeypatch.setattr(client,'current_defaults',lambda:{'model':'default'})
    monkeypatch.setattr(client,'rpc',lambda *a,**kw:{'turn':{'id':'t'}})
    events=[
        {'method':'item/started','params':{'threadId':'daily','turnId':'t'}},
        {'method':'item/completed','params':{'threadId':'daily','turnId':'t','item':{'type':'agentMessage','text':'完成'}}},
        {'method':'turn/completed','params':{'threadId':'daily','turn':{'id':'t','status':'completed'}}}]
    class Events:
        def get(self,timeout):
            clock[0]+=8
            return events.pop(0)
    client.events=Events()
    result=client.run('daily','任务',lambda:False,threading.Event(),lambda _:None,timeout=10,raw_text=True)
    assert result['text']=='完成' and clock[0]==24


def test_silent_turn_still_interrupts_when_watchdog_expires(monkeypatch):
    import queue
    from backend.core.codex import wechat_agent as transport
    client=transport.CodexWechatClient()
    clock,calls=[0.0],[]
    monkeypatch.setattr(transport.time,'monotonic',lambda:clock[0])
    monkeypatch.setattr(client,'current_defaults',lambda:{'model':'default'})
    def rpc(method,params):
        calls.append(method)
        return {'turn':{'id':'t'}}
    monkeypatch.setattr(client,'rpc',rpc)
    class Events:
        def get(self,timeout):
            clock[0]+=11
            raise queue.Empty
    client.events=Events()
    with pytest.raises(TimeoutError,match='inactive'):
        client.run('daily','任务',lambda:False,threading.Event(),lambda _:None,timeout=10)
    assert calls==['turn/start','turn/interrupt']


def test_transport_activity_and_final_ignore_late_other_turn_events(monkeypatch):
    from backend.core.codex import wechat_agent as transport
    client, activity = transport.CodexWechatClient(), []
    monkeypatch.setattr(client, 'current_defaults', lambda: {'model': 'default'})
    def start(*args, **kwargs):
        notifications = [{'method': 'turn/started', 'params': {'threadId': 'daily',
            'turn': {'id': 'current', 'status': 'inProgress'}}}]
        for turn_id, body in [('old', 'stale'), ('current', 'current result')]:
            notifications.append({'method': 'item/completed', 'params': {'threadId': 'daily',
                'turnId': turn_id, 'item': {'id': turn_id, 'type': 'agentMessage', 'text': body}}})
        notifications.extend([
            {'method': 'turn/completed', 'params': {'threadId': 'daily',
                'turn': {'id': 'current', 'status': 'completed'}}},
            {'method': 'turn/started', 'params': {'threadId': 'daily',
                'turn': {'id': 'goal', 'status': 'inProgress'}}}])
        # The reader can already receive the Goal before run drains the old reply.
        for event in notifications:
            client.observe_activity(event)
            client.events.put(event)
        return {'turn': {'id': 'current'}}
    monkeypatch.setattr(client, 'rpc', start)
    result = client.run('daily', 'task', lambda: False, threading.Event(), lambda _: None,
                        raw_text=True, on_activity=activity.append)
    assert result['text'] == 'current result'
    assert len(activity) == 4
    assert all(row['turn_id'] != 'old' for row in activity)
    assert activity[-1]['turn_id'] == 'goal' and activity[-1]['state'] == 'inProgress'
    # The inbox reply is done, but a Goal continuation can still own the model.
    client.observe_activity({'method': 'turn/started', 'params': {'threadId': 'daily',
        'turn': {'id': 'goal', 'status': 'inProgress'}}})
    client.observe_activity({'method': 'turn/completed', 'params': {'threadId': 'daily',
        'turn': {'id': 'current', 'status': 'completed'}}})
    assert activity[-1]['turn_id'] == 'goal' and activity[-1]['state'] == 'inProgress'
    client.observe_activity({'method': 'turn/completed', 'params': {'threadId': 'daily',
        'turn': {'id': 'goal', 'status': 'completed'}}})
    assert activity[-1]['turn_id'] == 'goal' and activity[-1]['state'] == 'completed'


@pytest.mark.parametrize('completed', [False, True])
def test_transport_eof_marks_live_goal_lost_and_preserves_completed_turn(completed):
    from types import SimpleNamespace
    from backend.core.codex.wechat_agent import CodexWechatClient
    client, records = CodexWechatClient(), []
    client.activity_observers['daily'] = records.append
    client.observe_activity({'method': 'turn/started', 'params': {'threadId': 'daily',
        'turn': {'id': 'goal', 'status': 'inProgress'}}})
    if completed:
        client.observe_activity({'method': 'turn/completed', 'params': {'threadId': 'daily',
            'turn': {'id': 'goal', 'status': 'completed'}}})
    client.process = SimpleNamespace(stdout=[])
    client._read()
    assert records[-1]['state'] == ('completed' if completed else 'transportLost')
    assert len(records) == 2
    client.observe_activity({'method': 'item/completed', 'params': {'threadId': 'daily',
        'turnId': 'goal', 'item': {'id': 'late', 'type': 'agentMessage'}}})
    assert len(records) == 2






def test_reload_request_is_deduplicated_and_uses_background_launcher(store,monkeypatch):
    import psutil
    from backend.core.messaging import wechat_agent as agent
    from backend.core.services import launcher
    from backend.core import temp_paths
    launched=[]
    monkeypatch.setattr(agent,'agent_root',lambda:store.path.parent)
    monkeypatch.setattr(temp_paths,'codeyun_temp_root',lambda *args:store.path.parent)
    monkeypatch.setattr(psutil,'pid_exists',lambda pid:pid==12345)
    class Process:
        pid=12345
    monkeypatch.setattr(launcher,'popen_service',lambda command,**kw:launched.append(command) or Process())
    result=agent.request_wechat_agent_reload()
    assert result['status']=='scheduled'
    assert agent.request_wechat_agent_reload()==result
    assert len(launched)==1 and launched[0][-1]=='reload-when-idle'


def private_service(store, sender=None, source=None):
    from backend.core.messaging.wechat_agent import OWNER_ACCOUNT
    hook = {**HOOK, "key": "owner", "chat_id": OWNER_ACCOUNT, "kind": "owner_private"}
    svc = WechatAgentService({"accounts": [ATTENDANCE_ACCOUNT], "hooks": [hook]}, store=store,
                             source_factory=lambda _: source or Source(store), sender=sender or (lambda *a, **kw: {}))
    return svc, hook


def owner_event(seq, text, **kwargs):
    from backend.core.messaging.wechat_agent import OWNER_ACCOUNT
    return {**message(seq, text, sender=OWNER_ACCOUNT), "chat_id": OWNER_ACCOUNT, **kwargs}


























def test_compression_contract_uses_summary_instead_of_last_reply(monkeypatch):
    from backend.core.codex.wechat_agent import CodexWechatClient
    client = CodexWechatClient()
    calls = []
    def run(thread_id, prompt, *args, **kwargs):
        calls.append((thread_id, json.loads(prompt)))
        return {'summary':'旧任务完成；第二项待办', 'text':'不应作为交接'}
    monkeypatch.setattr(client, 'run', run)
    assert client.compress_background('old', '此前约定', threading.Event()) == '旧任务完成；第二项待办'
    assert calls[0][0] == 'old'
    assert calls[0][1]['previous_handoff'] == '此前约定'
    monkeypatch.setattr(client, 'run', lambda *a, **k: {'summary':''})
    with pytest.raises(ValueError, match='old conversation retained'):
        client.compress_background('old', '', threading.Event())














def test_wal_replay_only_includes_valid_committed_frames():
    import struct
    from pyxllib.autogui.wechat_updates import _checksum
    page_size = 4096
    header = struct.pack(">IIIIII", 0x377f0682, 3007000, page_size, 1, 123, 456)
    sums = _checksum(header, (0, 0), "<")
    wal = header + struct.pack(">II", *sums)
    for pgno, size in [(1, 1), (2, 0)]:
        frame = struct.pack(">IIII", pgno, size, 123, 456)
        page = bytes([pgno]) * page_size
        sums = _checksum(frame[:8] + page, sums, "<")
        wal += frame + struct.pack(">II", *sums) + page
    assert [frame[0] for frame in committed_wal_frames(wal)] == [1]
    assert [frame[0] for frame in committed_wal_frames(wal[:-100])] == [1]
    assert [frame[0] for frame in committed_wal_frames(wal[:-1] + b"x")] == [1]
















def test_xml_projection_preserves_quotes_links_and_attachment_identity():
    from backend.core.messaging.wechat_agent import model_message
    quoted = message(1, 'user:\n<msg><appmsg><title>@考勤 继续</title><type>57</type>'
                     '<refermsg><displayname>学员</displayname><content>第3课0%</content><svrid>123</svrid></refermsg>'
                     '</appmsg></msg>')
    result = model_message(quoted)
    assert result["text"] == "@考勤 继续"
    assert result["quote"] == {"displayname": "学员", "content": "第3课0%", "svrid": "123"}
    image = {**message(2, '<msg><img aeskey="secret" /></msg>'), "local_id": 17, "message_type": 3}
    projected = model_message(image)
    assert projected["local_id"] == 17 and projected["message_type"] == 3
    assert "aeskey" not in projected["text"]
    unknown = '<msg><unknown>业务原文</unknown></msg>'
    assert model_message(message(3, unknown))["text"] == unknown








def test_public_history_receipt_requires_exact_user_input(monkeypatch):
    from backend.core.codex.wechat_agent import CodexWechatClient
    client = CodexWechatClient()
    def rpc(method, params):
        assert method == "thread/read" and params == {"threadId": "daily", "includeTurns": True}
        return {"thread": {"turns": [{"items": [
            {"type": "agentMessage", "text": "not a receipt"},
            {"type": "userMessage", "content": [{"type": "text", "text": "abcd"}]}]}]}}
    monkeypatch.setattr(client, "rpc", rpc)
    assert client.has_user_input("daily", "abcd")
    assert not client.has_user_input("daily", "abc")


















def test_config_compare_and_set_preserves_concurrent_changes(tmp_path, monkeypatch):
    import backend.core.messaging.wechat_agent as module
    monkeypatch.setattr(module,'agent_root',lambda:tmp_path)
    initial = module.save_config({'accounts':[ATTENDANCE_ACCOUNT],'hooks':[]})
    updated = {**initial,'reply_max_chars':500}
    module.save_config(updated, expected_config=initial)
    with pytest.raises(RuntimeError, match='其他操作更新'):
        module.save_config(initial, expected_config=initial)
    assert module.load_config()['reply_max_chars'] == 500


@pytest.mark.parametrize('active_turn,active_goal', [(True, False), (False, True)])
def test_writer_conflict_cannot_duplicate_active_business(monkeypatch, active_turn, active_goal):
    from backend.core.codex.wechat_agent import CodexWechatClient
    client, calls = CodexWechatClient(), []
    monkeypatch.setattr(client, 'start', lambda: None)
    def rpc(method, params):
        calls.append(method)
        if method == 'thread/resume':
            raise RuntimeError('thread old already has an active writer')
        if method == 'thread/read':
            return {'thread': {'status': {'type': 'notLoaded'}, 'turns': [{'status': 'inProgress' if active_turn else 'completed'}]}}
        if method == 'thread/goal/get':
            return {'goal': {'status': 'active' if active_goal else 'complete'}}
        raise AssertionError('must not fork or start another operator')
    monkeypatch.setattr(client, 'rpc', rpc)
    with pytest.raises(RuntimeError, match='Writer recovery refused'):
        client.open_thread('old', 'WeChat')
    assert 'thread/fork' not in calls




def test_schema_recovery_preserves_active_goal_between_turns(monkeypatch):
    from backend.core.codex.wechat_agent import CodexWechatClient
    client, calls = CodexWechatClient(), []
    monkeypatch.setattr(client, 'start', lambda: None)
    def rpc(method, params):
        calls.append(method)
        if method == 'thread/read':
            return {'thread': {'status': {'type': 'notLoaded'}, 'turns': [{'status': 'completed'}]}}
        if method == 'thread/goal/get':
            return {'goal': {'status': 'active'}}
        raise AssertionError('must preserve the unfinished Goal host')
    monkeypatch.setattr(client, 'rpc', rpc)
    assert client.open_thread('old', 'WeChat', recover_output_schema=True) == 'old'
    assert calls == ['thread/goal/get']


def test_schema_mismatch_retries_same_goal_host_without_schema(monkeypatch):
    import threading
    from backend.core.codex.wechat_agent import CodexWechatClient
    client, calls = CodexWechatClient(), []
    monkeypatch.setattr(client, 'current_defaults', lambda: {})
    def rpc(method, params):
        calls.append((method, params))
        if method == 'thread/goal/get':
            return {'goal': {'status': 'active'}}
        if len(calls) == 1:
            raise RuntimeError('ActiveTurnOutputSchemaMismatch')
        assert method == 'turn/start'
        return {'turn': {'id': 'accepted'}}
    monkeypatch.setattr(client, 'rpc', rpc)
    client.events.put({'method': 'turn/completed', 'params': {
        'threadId': 'old', 'turn': {'id': 'accepted', 'status': 'interrupted'}}})
    result = client.run('old', 'inbox', lambda: False, threading.Event(), lambda _: None)
    assert result == {'interrupted': True}
    assert [m for m, _ in calls] == ['turn/start', 'thread/goal/get', 'turn/start']
    assert calls[0][1]['threadId'] == calls[2][1]['threadId'] == 'old'
    assert 'outputSchema' not in calls[2][1]




REVOKE = '<sysmsg type="revokemsg"><revokemsg><content>"影蕴" 撤回了一条消息</content></revokemsg></sysmsg>'


def recall(seq, **extra):
    """微信原地改写原记录：撤回通知与原消息同一消息 id。"""
    return {**message(seq, REVOKE, sender=""), "message_type": 10000, **extra}


def test_recall_notice_with_same_message_id_marks_original(store):
    ingest(store, message(1, "@考勤返款 查一下"), message(2, "@考勤返款 另一件事"))
    assert ingest(store, recall(1)) == 0  # 同一消息 id 不另起一行
    assert store.recalled_seqs(ATTENDANCE_ACCOUNT, HOOK["chat_id"]) == {1}
    assert [m["seq"] for m in store.pending_messages("test")] == [2]
    assert [m["seq"] for m in store.messages("test")] == [1, 2]  # 历史不删


def test_recall_notice_on_new_row_matches_original_by_server_id(store):
    ingest(store, {**message(1, "@考勤返款 查一下"), "server_id": "777"})
    ingest(store, recall(9, server_id="777"))
    assert store.recalled_seqs(ATTENDANCE_ACCOUNT, HOOK["chat_id"]) == {1}


def test_recall_revision_marks_known_original_without_new_row(store):
    ingest(store, message(1, "@考勤返款 查一下"))
    assert ingest(store, recall(1, revision="recalled"), recall(7, revision="recalled")) == 0
    assert store.recalled_seqs(ATTENDANCE_ACCOUNT, HOOK["chat_id"]) == {1}
    assert [m["seq"] for m in store.messages("test")] == [1]  # 未入库过的改写不补成新消息





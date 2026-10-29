"""平滑重载等待直连轮次：direct.sqlite 有 running 轮次时不停服务，结束后才重载。"""
import sqlite3

from backend.core.messaging import wechat_agent
from backend.core.messaging.wechat_agent_store import AgentStore
from backend.core.messaging.wechat_direct.store import DirectStore, direct_turns_running


def test_direct_turns_running_reads_only_running_rows(tmp_path):
    path = tmp_path / 'direct.sqlite'
    assert direct_turns_running(path) is False  # 库不存在
    store = DirectStore(path)
    store.ensure_chat('k', 0)
    assert direct_turns_running(path) is False
    turn = store.begin_turn('k', session_id='s', seqs=[1], through_seq=1, prompt='p')
    assert direct_turns_running(path) is True
    store.finish_turn(turn, status='replied', raw_text='r', sent_text='r')
    assert direct_turns_running(path) is False
    (tmp_path / 'bad.sqlite').write_bytes(b'not a database')
    assert direct_turns_running(tmp_path / 'bad.sqlite') is True  # 读失败宁可等


def test_reload_waits_for_running_direct_turn(tmp_path, monkeypatch):
    monkeypatch.setattr(wechat_agent, 'agent_root', lambda: tmp_path)
    AgentStore(tmp_path / 'events.sqlite')
    direct = DirectStore(tmp_path / 'direct.sqlite')
    direct.ensure_chat('k', 0)
    turn = direct.begin_turn('k', session_id='s', seqs=[1], through_seq=1, prompt='p')
    clock = {'now': 0.0}
    events = []
    polls = {'n': 0}

    def status():
        polls['n'] += 1
        if polls['n'] == 4:  # 直连轮次在若干次轮询后结束
            direct.finish_turn(turn, status='replied', raw_text='r', sent_text='r')
            events.append('turn finished')
        return {'hooks': [], 'running': True, 'outbox': [], 'external_worker': {'pid': 1}}

    def sleep(seconds):
        clock['now'] += seconds

    monkeypatch.setattr(wechat_agent, 'wechat_agent_status', status)
    monkeypatch.setattr(wechat_agent.time, 'monotonic', lambda: clock['now'])
    monkeypatch.setattr(wechat_agent.time, 'sleep', sleep)
    monkeypatch.setattr(wechat_agent, 'stop_wechat_agent_service', lambda: events.append('stop'))
    monkeypatch.setattr(wechat_agent, 'start_wechat_agent_service',
                        lambda: events.append('start') or {'external_worker': {'pid': 2}})
    wechat_agent.reload_wechat_agent_service_when_idle(timeout=600)
    assert events == ['turn finished', 'stop', 'start']  # 轮次结束前绝不 stop


def test_reload_ignores_stale_running_rows_when_service_is_down(tmp_path, monkeypatch):
    monkeypatch.setattr(wechat_agent, 'agent_root', lambda: tmp_path)
    AgentStore(tmp_path / 'events.sqlite')
    direct = DirectStore(tmp_path / 'direct.sqlite')
    direct.ensure_chat('k', 0)
    direct.begin_turn('k', session_id='s', seqs=[1], through_seq=1, prompt='p')  # 崩溃遗留
    clock, events = {'now': 0.0}, []
    monkeypatch.setattr(wechat_agent, 'wechat_agent_status',
                        lambda: {'hooks': [], 'running': False, 'outbox': [], 'external_worker': {}})
    monkeypatch.setattr(wechat_agent.time, 'monotonic', lambda: clock['now'])
    monkeypatch.setattr(wechat_agent.time, 'sleep', lambda s: clock.__setitem__('now', clock['now'] + s))
    monkeypatch.setattr(wechat_agent, 'stop_wechat_agent_service', lambda: events.append('stop'))
    monkeypatch.setattr(wechat_agent, 'start_wechat_agent_service', lambda: events.append('start') or {})
    wechat_agent.reload_wechat_agent_service_when_idle(timeout=600)
    assert events == ['stop', 'start']  # 服务没在跑：遗留 running 不挡重载（启动时 recover 会清理）
    assert sqlite3.connect(tmp_path / 'direct.sqlite').execute("SELECT status FROM turns").fetchone()[0] == 'running'

"""direct.sqlite：直连聊天的提交游标、轮次和发送记录；events.sqlite 只读。

发送状态 sending -> sent | uncertain；uncertain 不自动重发，与旧 outbox 规则一致。
"""
from __future__ import annotations

from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3
import time
import uuid

from filelock import FileLock

TURN_STATUSES = {'running', 'ready', 'replied', 'failed', 'interrupted'}
SEND_KINDS = {'reply', 'notice', 'full', 'btw', 'image', 'file'}  # 仅 reply 属于对话流
SEND_STATUSES = {'sending', 'sent', 'uncertain', 'failed'}  # failed：附件发送失败，不重试


def read_inbox(events_path: Path, account_id: str, chat_id: str, after: int, *,
               limit: int = 1000, local_id: int | None = None, seqs: list[int] | None = None,
               through: int | None = None, recent: bool = False) -> tuple[list[dict], set[int]]:
    """只读 inbox：返回 seq>after 的事件（含 seq）和其中属于工程命令的 seq。

    已撤回的消息不返回。recent 读取上界 through 内最新的 limit 条，返回顺序仍为从旧到新。
    """
    conn = sqlite3.connect(f'{Path(events_path).resolve().as_uri()}?mode=ro', uri=True, timeout=15)
    try:
        conn.row_factory = sqlite3.Row
        recalled = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='recalled_messages'").fetchone()
        rows = conn.execute('SELECT i.seq,i.data,EXISTS(SELECT 1 FROM command_inbox c WHERE c.seq=i.seq) AS command '
                            'FROM inbox i WHERE i.account_id=? AND i.chat_id=? AND i.seq>?'
                            + (' AND NOT EXISTS (SELECT 1 FROM recalled_messages rc WHERE rc.seq=i.seq)' if recalled else '')
                            + (" AND CAST(json_extract(i.data,'$.local_id') AS INTEGER)=?" if local_id is not None else '')
                            + (' AND i.seq IN (SELECT value FROM json_each(?))' if seqs is not None else '')
                            + (' AND i.seq<=?' if through is not None else '')
                            + (' ORDER BY i.seq DESC LIMIT ?' if recent else ' ORDER BY i.seq LIMIT ?'),
                            (account_id, chat_id, after, *(() if local_id is None else (local_id,)),
                             *(() if seqs is None else (json.dumps(seqs),)),
                             *(() if through is None else (through,)), limit)).fetchall()
        if recent:
            rows.reverse()
    finally:
        conn.close()
    return [{**json.loads(r['data']), 'seq': r['seq']} for r in rows], {r['seq'] for r in rows if r['command']}


def direct_turns_running(path: Path) -> bool:
    """只读：direct.sqlite 是否有执行中的轮次（供重载等待）。库不存在视为没有；读失败视为有（宁可多等，
    等待超时后重载会恢复原状并报失败，不会中断执行中的轮次）。

    running 与 begin_turn 同事务写入、finish_turn 时清除；服务启动时 recover() 会把崩溃遗留的
    running 改为 interrupted，所以服务在运行时看到的 running 都是真实在跑的轮次。
    """
    path = Path(path)
    if not path.exists():
        return False
    try:
        conn = sqlite3.connect(f'{path.resolve().as_uri()}?mode=ro', uri=True, timeout=5)
        try:
            return (conn.execute("SELECT 1 FROM turns WHERE status IN ('running','ready') LIMIT 1").fetchone() is not None
                    or conn.execute("SELECT 1 FROM sends WHERE status='sending' LIMIT 1").fetchone() is not None)
        finally:
            conn.close()
    except sqlite3.Error:
        return True


class DirectStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # WAL activation itself may fail immediately under concurrent first
        # opens, before SQLite's busy timeout can help. Own initialization as
        # one cross-process operation; callers never need to orchestrate it.
        with FileLock(str(self.path) + '.schema.lock', timeout=15):
            self._initialize()

    def _initialize(self):
        # executescript 自带提交，建表不放进显式事务。
        conn = sqlite3.connect(self.path, timeout=15)
        try:
            conn.execute('PRAGMA journal_mode=WAL')
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS chats(
                    key TEXT PRIMARY KEY, cursor_seq INTEGER NOT NULL DEFAULT 0, updated REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS turns(
                    id INTEGER PRIMARY KEY AUTOINCREMENT, chat_key TEXT NOT NULL, session_id TEXT NOT NULL,
                    seqs TEXT NOT NULL, through_seq INTEGER NOT NULL, prompt TEXT NOT NULL,
                    raw_text TEXT, sent_text TEXT, summarized INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL, error TEXT, started REAL NOT NULL, finished REAL,
                    accepted REAL, relays INTEGER NOT NULL DEFAULT 0, generation INTEGER NOT NULL DEFAULT 0,
                    last_event_at REAL, latest TEXT NOT NULL DEFAULT '');
                CREATE INDEX IF NOT EXISTS turns_chat ON turns(chat_key,id);
                CREATE TABLE IF NOT EXISTS sends(
                    id INTEGER PRIMARY KEY AUTOINCREMENT, chat_key TEXT NOT NULL, turn_id INTEGER,
                    kind TEXT NOT NULL, text TEXT NOT NULL, status TEXT NOT NULL, result TEXT,
                    created REAL NOT NULL, updated REAL NOT NULL);
                CREATE INDEX IF NOT EXISTS sends_turn ON sends(turn_id,kind);
                CREATE TABLE IF NOT EXISTS btw(
                    id INTEGER PRIMARY KEY AUTOINCREMENT, chat_key TEXT NOT NULL, seq INTEGER NOT NULL,
                    question TEXT NOT NULL, raw_text TEXT, sent_text TEXT, status TEXT NOT NULL,
                    created REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS operational_notes(
                    chat_key TEXT NOT NULL, message TEXT NOT NULL, created REAL NOT NULL,
                    PRIMARY KEY(chat_key,message));
                CREATE TABLE IF NOT EXISTS manual_replies(
                    chat_key TEXT NOT NULL, local_id INTEGER NOT NULL, event TEXT NOT NULL,
                    turn_id INTEGER, PRIMARY KEY(chat_key,local_id));
                CREATE TABLE IF NOT EXISTS deferred_wake(
                    chat_key TEXT NOT NULL, seq INTEGER NOT NULL, context TEXT NOT NULL,
                    created REAL NOT NULL, PRIMARY KEY(chat_key,seq));
                CREATE TABLE IF NOT EXISTS goals(
                    chat_key TEXT PRIMARY KEY, objective TEXT NOT NULL,
                    next_instruction TEXT NOT NULL DEFAULT '', status TEXT NOT NULL,
                    rounds INTEGER NOT NULL DEFAULT 0, max_rounds INTEGER NOT NULL DEFAULT 10,
                    interval_seconds REAL NOT NULL DEFAULT 90, anchor_local_id INTEGER,
                    anchor_seq INTEGER, last_queued_at REAL NOT NULL DEFAULT 0,
                    last_turn_id INTEGER, created REAL NOT NULL, updated REAL NOT NULL);
            """)
            migrations = {'chats': {'awake_until': 'REAL NOT NULL DEFAULT 0'}, 'turns': {
                'delivery_context': 'TEXT', 'request_seqs': "TEXT NOT NULL DEFAULT '[]'", 'replay_of': 'INTEGER',
                'manual_local_id': 'INTEGER', 'model_accepted': 'INTEGER', 'execution_generation': 'INTEGER'}}
            if any(set(fields) - {r[1] for r in conn.execute(f'PRAGMA table_info({table})')}
                   for table, fields in migrations.items()):
                # Serialize upgrades across the web process, heartbeat reader
                # and worker. Recheck after taking the write lock; ordinary
                # already-upgraded readers never acquire it.
                conn.execute('BEGIN IMMEDIATE')
                for table, fields in migrations.items():
                    columns = {r[1] for r in conn.execute(f'PRAGMA table_info({table})')}
                    for field, declaration in fields.items():
                        if field not in columns:
                            conn.execute(f'ALTER TABLE {table} ADD COLUMN {field} {declaration}')
                conn.commit()
        finally:
            conn.close()

    @contextmanager
    def transaction(self, *, write: bool = True):
        conn = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            yield conn
            conn.execute('COMMIT')
        except BaseException:
            if conn.in_transaction:
                conn.execute('ROLLBACK')
            raise
        finally:
            conn.close()

    # ---- 提交游标 ----
    def ensure_chat(self, key: str, cursor_seq: int) -> int:
        """首次登记时把游标放到登记时刻的最新 seq，历史消息不补交；已登记的保持原游标。"""
        with self.transaction() as conn:
            conn.execute('INSERT OR IGNORE INTO chats(key,cursor_seq,updated) VALUES(?,?,?)', (key, cursor_seq, time.time()))
            return conn.execute('SELECT cursor_seq FROM chats WHERE key=?', (key,)).fetchone()[0]

    def follow_until(self, key: str) -> float:
        with self.transaction(write=False) as conn:
            row = conn.execute('SELECT awake_until FROM chats WHERE key=?', (key,)).fetchone()
            return row[0] if row else 0.0

    def set_follow_until(self, key: str, until: float):
        with self.transaction() as conn:
            conn.execute('UPDATE chats SET awake_until=? WHERE key=?', (until, key))

    def skip_through(self, key: str, through: int):
        """Explicitly discard disabled-period backlog; never move a cursor backwards."""
        with self.transaction() as conn:
            conn.execute('UPDATE chats SET cursor_seq=MAX(cursor_seq,?),updated=? WHERE key=?',
                         (through, time.time(), key))

    def cursor(self, key: str) -> int:
        with self.transaction(write=False) as conn:
            row = conn.execute('SELECT cursor_seq FROM chats WHERE key=?', (key,)).fetchone()
            return row[0] if row else 0

    # ---- 轮次 ----
    def defer_wake(self, key: str, seq: int, *, bot_name: str, last_reply: str, recent: list[str],
                   source_turn_id: int | None = None):
        """Persist original judgment context, independently of the submission cursor.

        Message content/identity stays in the inbox and is revalidated on recovery.
        Repeated polls never replace the original context with a later reply.
        """
        context = {'bot_name': bot_name, 'last_reply': last_reply, 'recent': recent, 'source_turn_id': source_turn_id}
        with self.transaction() as conn:
            conn.execute('INSERT OR IGNORE INTO deferred_wake VALUES(?,?,?,?)',
                         (key, seq, json.dumps(context), time.time()))

    def deferred_wakes(self, key: str, *, through: int | None = None) -> list[dict]:
        with self.transaction(write=False) as conn:
            rows = conn.execute('SELECT seq,context FROM deferred_wake WHERE chat_key=?'
                                + (' AND seq<=?' if through is not None else '') + ' ORDER BY seq',
                                (key,) if through is None else (key, through)).fetchall()
            return [{'seq': r['seq'], **json.loads(r['context'])} for r in rows]

    def discard_deferred_wakes(self, key: str):
        """Explicitly disabling the bot/follow policy cancels pending judgments."""
        with self.transaction() as conn:
            conn.execute('DELETE FROM deferred_wake WHERE chat_key=?', (key,))

    def discard_wake_recovery(self, key: str):
        """Owner reset cancels unclaimed automatic recoveries, preserving explicit replays."""
        with self.transaction() as conn:
            conn.execute('DELETE FROM deferred_wake WHERE chat_key=?', (key,))
            conn.execute("DELETE FROM manual_replies WHERE chat_key=? AND turn_id IS NULL "
                         "AND json_extract(event,'$._wake_recovery')=1", (key,))

    def deferred_wake_status(self, key: str) -> dict:
        """Bounded operational evidence, independent of worker heartbeat; no message/context text."""
        with self.transaction(write=False) as conn:
            count, oldest = conn.execute('SELECT COUNT(*),MIN(created) FROM deferred_wake WHERE chat_key=?',
                                         (key,)).fetchone()
            seqs = [r[0] for r in conn.execute('SELECT seq FROM deferred_wake WHERE chat_key=? ORDER BY seq LIMIT 20',
                                              (key,))]
            return {'count': count, 'oldest_at': oldest, 'seqs': seqs, 'truncated': count > len(seqs)}

    def resolve_deferred_wake(self, key: str, seq: int, *, event: dict | None = None):
        """Atomically discard a decided candidate or queue its exact recovered request.

        Accepted requests and existing explicit replays are never duplicated or
        overwritten. A recovered request keeps its original sender and content.
        """
        if event is not None and (event.get('seq') != seq or int(event.get('local_id') or 0) <= 0):
            raise ValueError('恢复候选消息身份不一致')
        with self.transaction() as conn:
            candidate = conn.execute('SELECT context FROM deferred_wake WHERE chat_key=? AND seq=?', (key, seq)).fetchone()
            if not candidate:
                return
            accepted = conn.execute('SELECT 1 FROM turns t,json_each(t.request_seqs) r '
                'WHERE t.chat_key=? AND t.accepted IS NOT NULL AND r.value=? LIMIT 1', (key, seq)).fetchone()
            if event is not None and not accepted:
                recovered = {**event, '_manual_reply_attempt': uuid.uuid4().hex, '_wake_recovery': True}
                if source := json.loads(candidate['context']).get('source_turn_id'):
                    recovered['_wake_source_turn_id'] = source
                conn.execute('INSERT OR IGNORE INTO manual_replies VALUES(?,?,?,NULL)',
                             (key, int(event['local_id']), json.dumps(recovered)))
            conn.execute('DELETE FROM deferred_wake WHERE chat_key=? AND seq=?', (key, seq))

    def queue_manual_reply(self, key: str, event: dict, *, retry_turn_id: int | None = None,
                           instruction: str = '', requeue: bool = False) -> dict:
        """Queue a replay; retry_turn_id reopens only that completed attempt, idempotently.

        ``instruction`` is the operator's own task for this turn (工程追加一轮)。
        A still-pending anchor accepts a newer instruction; repeating the same
        instruction keeps the original attempt identity.
        ``requeue`` reopens an anchor whose earlier turn already finished, so the same
        original message can drive another round without fabricating a new message.
        """
        local_id = int(event['local_id'])
        # Persist one identity per explicit attempt. Polling/restarts reuse it;
        # retrying a finished turn may refresh failed attachment acquisition.
        event = {**event, '_manual_reply_attempt': uuid.uuid4().hex}
        if instruction.strip():
            event['_operator_instruction'] = instruction.strip()[:6000]
        with self.transaction() as conn:
            existing = conn.execute('SELECT turn_id,event FROM manual_replies WHERE chat_key=? AND local_id=?',
                                    (key, local_id)).fetchone()
            if requeue and existing is not None:
                if existing['turn_id'] is not None:
                    previous = conn.execute('SELECT status FROM turns WHERE id=?', (existing['turn_id'],)).fetchone()
                    if previous is not None and previous['status'] in ('running', 'ready'):
                        raise ValueError('该消息的轮次仍在执行，不能重复排队')
                conn.execute('UPDATE manual_replies SET turn_id=NULL,event=? WHERE chat_key=? AND local_id=?',
                             (json.dumps(event), key, local_id))
            elif existing is None:
                conn.execute('INSERT OR IGNORE INTO manual_replies VALUES(?,?,?,NULL)',
                             (key, local_id, json.dumps(event)))
            elif existing['turn_id'] is None and instruction.strip():
                # 尚未执行的锚点可以用新交办替换旧交办；同一指令不应重置尝试身份。
                if json.loads(existing['event']).get('_operator_instruction', '') != event['_operator_instruction']:
                    conn.execute('UPDATE manual_replies SET event=? WHERE chat_key=? AND local_id=?',
                                 (json.dumps(event), key, local_id))
            row = conn.execute('SELECT turn_id FROM manual_replies WHERE chat_key=? AND local_id=?',
                               (key, local_id)).fetchone()
            # 精确指定已结束的旧轮次，重复请求不会重置后续轮次。
            if retry_turn_id is not None and row['turn_id'] == retry_turn_id:
                previous = conn.execute('SELECT status FROM turns WHERE id=? AND chat_key=?',
                                        (retry_turn_id, key)).fetchone()
                if previous is None or previous['status'] in ('running', 'ready'):
                    raise ValueError('只能重新处理已结束的补回复轮次')
                conn.execute('UPDATE manual_replies SET turn_id=NULL,event=? WHERE chat_key=? AND local_id=?',
                             (json.dumps(event), key, local_id))
                return {'local_id': local_id, 'turn_id': None}
            return {'local_id': local_id, 'turn_id': row['turn_id']}

    def pending_manual_reply(self, key: str) -> dict | None:
        with self.transaction(write=False) as conn:
            row = conn.execute('SELECT event FROM manual_replies WHERE chat_key=? AND turn_id IS NULL '
                               'ORDER BY rowid LIMIT 1', (key,)).fetchone()
            return json.loads(row['event']) if row else None

    def turn_input_events(self, key: str, turn_id: int, *, events_path: Path) -> list[dict]:
        """Resolve the exact archived inputs of this chat's turn, never a nearby-message guess.

        Withdrawn/missing inputs make replay incomplete. Account/chat boundaries
        are enforced again when reading the durable inbox.
        """
        turn = self.turn(turn_id)
        if turn is None or turn['chat_key'] != key:
            raise ValueError('轮次不属于当前聊天')
        from backend.core.messaging.wechat_direct.config import load_config
        chat = next((c for c in load_config()['chats'] if c['key'] == key), None)
        if chat is None:
            raise ValueError('当前聊天已取消登记')
        seqs = sorted(set(turn['seqs']))
        if not seqs:
            raise ValueError('原任务没有可恢复的消息清单')
        events, commands = read_inbox(events_path, chat['account_id'], chat['chat_id'], 0,
                                      seqs=seqs, limit=len(seqs))
        if {e['seq'] for e in events} != set(seqs) or commands:
            raise ValueError('原任务消息已撤回或归档不完整，无法原样重试')
        return events

    def queue_turn_retry(self, key: str, turn_id: int, *, events_path: Path) -> dict:
        """Explicit, idempotent replay of one failed task, retaining its exact request/material manifest.

        Repeating the same turn id returns its queued/executed successor. To
        retry that successor after another failure, explicitly name its id.
        Uncertain outgoing delivery always requires reconciliation first.
        """
        if type(turn_id) is not int or not 0 < turn_id < 2**63:
            raise ValueError('任务编号必须是有效的正整数')
        turn = self.turn(turn_id)
        if turn is None or turn['chat_key'] != key:
            raise ValueError('轮次不属于当前聊天')
        if turn['status'] not in {'failed', 'interrupted'}:
            raise ValueError('只能重试已失败或中断的任务')
        self.retry_delivery_receipts(key, turn_id)  # validate provenance before queueing
        with self.transaction(write=False) as conn:
            successor = conn.execute('SELECT id FROM turns WHERE chat_key=? AND replay_of=? ORDER BY id DESC LIMIT 1',
                                     (key, turn_id)).fetchone()
            if successor:
                return {'turn_id': successor['id'], 'retry_of': turn_id}
            if conn.execute('SELECT 1 FROM manual_replies WHERE chat_key=? AND turn_id IS NULL '
                            "AND json_extract(event,'$._retry_turn_id')=?", (key, turn_id)).fetchone():
                return {'turn_id': None, 'retry_of': turn_id}
        requests = turn['request_seqs']
        if not requests:
            raise ValueError('旧轮次缺少请求清单，请指定原消息补回复')
        events = self.turn_input_events(key, turn_id, events_path=events_path)
        anchor = next((e for e in reversed(events) if e['seq'] in requests), None)
        if anchor is None:
            raise ValueError('原任务的请求消息未能恢复')
        local_id = int(anchor['local_id'])
        with self.transaction() as conn:
            successor = conn.execute('SELECT id FROM turns WHERE chat_key=? AND replay_of=? ORDER BY id DESC LIMIT 1',
                                     (key, turn_id)).fetchone()
            if successor:
                return {'turn_id': successor['id'], 'retry_of': turn_id}
            current = conn.execute('SELECT status FROM turns WHERE chat_key=? AND id=?', (key, turn_id)).fetchone()
            if current is None or current['status'] not in {'failed', 'interrupted'}:
                raise ValueError('原任务状态已变化，请重新核对')
            if conn.execute("SELECT 1 FROM turns WHERE chat_key=? AND status IN ('running','ready')", (key,)).fetchone():
                raise ValueError('当前聊天仍有正在处理的任务')
            if conn.execute("SELECT 1 FROM sends WHERE chat_key=? AND status IN ('sending','uncertain')", (key,)).fetchone():
                raise ValueError('发送结果尚未核验，请先核实送达，避免重复发送')
            previous = conn.execute('SELECT event,turn_id FROM manual_replies WHERE chat_key=? AND local_id=?',
                                    (key, local_id)).fetchone()
            if previous and previous['turn_id'] is None:
                if json.loads(previous['event']).get('_retry_turn_id') == turn_id:
                    return {'turn_id': None, 'retry_of': turn_id}
                raise ValueError('原请求已有待处理的补回复')
            event = {**anchor, '_retry_turn_id': turn_id, '_manual_reply_attempt': uuid.uuid4().hex}
            conn.execute('INSERT INTO manual_replies VALUES(?,?,?,NULL) ON CONFLICT(chat_key,local_id) '
                         'DO UPDATE SET event=excluded.event,turn_id=NULL', (key, local_id, json.dumps(event)))
        return {'turn_id': None, 'retry_of': turn_id}

    def manually_accepted_seqs(self, key: str, after: int) -> set[int]:
        """Keep every explicitly accepted task input out of later automatic submissions.

        The queue row points only to the latest attempt; the turn's durable
        manual marker preserves earlier accepted attempts when it is retried.
        """
        with self.transaction(write=False) as conn:
            return {r[0] for r in conn.execute(
                "SELECT source.value FROM turns t,json_each(t.seqs) source WHERE t.chat_key=? "
                "AND t.accepted IS NOT NULL AND source.value>? AND (t.manual_local_id IS NOT NULL "
                "OR EXISTS (SELECT 1 FROM manual_replies m WHERE m.turn_id=t.id))",
                (key, after))}

    def begin_turn(self, key: str, *, session_id: str, seqs: list[int], through_seq: int, prompt: str,
                   manual_local_id: int | None = None, request_seqs: list[int] | None = None,
                   execution_generation: int | None = None) -> int:
        """登记一轮（不推进游标）；同一聊天同时只允许一轮 running。游标在 accept_turn 时才前移。"""
        with self.transaction() as conn:
            request_seqs = sorted(set(request_seqs or []))
            if not set(request_seqs) <= set(seqs):
                raise ValueError('请求清单必须属于本轮输入消息')
            if conn.execute("SELECT 1 FROM turns WHERE chat_key=? AND status IN ('running','ready')", (key,)).fetchone():
                raise RuntimeError('该聊天已有正在执行的轮次')
            row = conn.execute('SELECT cursor_seq FROM chats WHERE key=?', (key,)).fetchone()
            if row is None or (manual_local_id is None and through_seq <= row[0]):
                raise RuntimeError('提交游标已变化，请重新选取消息')
            if manual_local_id is not None:
                through_seq = row[0]
            manual = conn.execute('SELECT event FROM manual_replies WHERE chat_key=? AND local_id=?',
                                  (key, manual_local_id)).fetchone() if manual_local_id is not None else None
            replay_of = json.loads(manual['event']).get('_retry_turn_id') if manual else None
            now = time.time()
            turn = conn.execute('INSERT INTO turns(chat_key,session_id,seqs,through_seq,prompt,status,started,request_seqs,replay_of,manual_local_id,model_accepted,execution_generation) '
                                "VALUES(?,?,?,?,?,'running',?,?,?,?,0,?)",
                                (key, session_id, json.dumps(seqs), through_seq, prompt, now,
                                 json.dumps(request_seqs), replay_of, manual_local_id, execution_generation)).lastrowid
            if manual_local_id is not None and not conn.execute(
                    'UPDATE manual_replies SET turn_id=? WHERE chat_key=? AND local_id=? AND turn_id IS NULL',
                    (turn, key, manual_local_id)).rowcount:
                raise RuntimeError('补回复请求已被领取')
            return turn

    def interrupt_expired_execution(self, key: str, generation: int) -> None:
        """Reconcile a predecessor only while holding the new execution fence."""
        with self.transaction() as conn:
            conn.execute("UPDATE manual_replies SET turn_id=NULL WHERE chat_key=? AND turn_id IN ("
                         "SELECT id FROM turns WHERE chat_key=? AND status='running' "
                         "AND execution_generation < ? AND accepted IS NULL)", (key, key, generation))
            conn.execute("UPDATE turns SET status='interrupted',error='execution_lease_expired',finished=? "
                         "WHERE chat_key=? AND status='running' AND execution_generation < ?",
                         (time.time(), key, generation))

    def interrupt_delivery(self, turn: int) -> None:
        """A successor preserves durable send intent and blocks unverified replay."""
        with self.transaction() as conn:
            now = time.time()
            conn.execute("UPDATE sends SET status='uncertain',updated=? WHERE turn_id=? AND status='sending'", (now, turn))
            conn.execute("UPDATE turns SET status='failed',finished=?,error=? WHERE id=? AND status='ready'",
                         (now, '回复投递曾被中断；保留原文待核验，不重复发送', turn))

    def accept_turn(self, turn_id: int, *, model_accepted: bool = False) -> bool:
        """Consume task input once; separately record a model's actual acceptance receipt.

        Preparation failure and owner cancellation are engineering dispositions,
        not evidence that a native session was ever created. Only the model
        adapter's on_accepted callback sets model_accepted=True.
        """
        with self.transaction() as conn:
            row = conn.execute('SELECT chat_key,through_seq,accepted FROM turns WHERE id=?', (turn_id,)).fetchone()
            if row is None:
                return False
            if model_accepted:
                conn.execute('UPDATE turns SET model_accepted=1 WHERE id=?', (turn_id,))
            if row['accepted'] is not None:
                return False
            now = time.time()
            conn.execute('UPDATE turns SET accepted=? WHERE id=?', (now, turn_id))
            conn.execute('UPDATE chats SET cursor_seq=MAX(cursor_seq,?),updated=? WHERE key=?',
                         (row['through_seq'], now, row['chat_key']))
            return True

    def steer_turn(self, turn_id: int, *, seqs: list[int], through_seq: int, prompt: str = '',
                   request_seqs: list[int] | None = None) -> bool:
        """本轮已接收的补充（含工程在模型前判定材料阻塞）：合并 seqs 并推进游标，不重复提交。"""
        with self.transaction() as conn:
            row = conn.execute('SELECT chat_key,seqs,through_seq,request_seqs FROM turns WHERE id=?', (turn_id,)).fetchone()
            if row is None or through_seq <= row['through_seq']:
                return False
            now = time.time()
            merged = sorted({*json.loads(row['seqs']), *seqs})
            requests = sorted({*json.loads(row['request_seqs']), *(request_seqs or [])})
            if not set(requests) <= set(merged):
                raise ValueError('请求清单必须属于本轮输入消息')
            conn.execute('UPDATE turns SET seqs=?,through_seq=?,request_seqs=? WHERE id=?',
                         (json.dumps(merged), through_seq, json.dumps(requests), turn_id))
            if prompt:
                conn.execute("UPDATE turns SET prompt=prompt || char(10) || ? WHERE id=?", (prompt, turn_id))
            conn.execute('UPDATE chats SET cursor_seq=MAX(cursor_seq,?),updated=? WHERE key=?',
                         (through_seq, now, row['chat_key']))
            return True

    def record_relay(self, turn_id: int, *, relays: int, generation: int, session_id: str | None = None):
        with self.transaction() as conn:
            conn.execute('UPDATE turns SET relays=?,generation=?,session_id=COALESCE(?,session_id) WHERE id=?',
                         (relays, generation, session_id, turn_id))

    def record_btw(self, key: str, *, seq: int, question: str, raw_text: str | None, sent_text: str, status: str):
        """插话单独记录；/full 只读主线 turns，主线提交也读不到（命令消息在 command_inbox）。"""
        with self.transaction() as conn:
            conn.execute('INSERT INTO btw(chat_key,seq,question,raw_text,sent_text,status,created) VALUES(?,?,?,?,?,?,?)',
                         (key, seq, question, raw_text, sent_text, status, time.time()))

    def btw_records(self, key: str) -> list[dict]:
        with self.transaction(write=False) as conn:
            return [dict(r) for r in conn.execute('SELECT * FROM btw WHERE chat_key=? ORDER BY id', (key,))]

    def update_runtime(self, turn_id: int, *, last_event_at: float, latest: str):
        """执行中进度落盘，服务重启后 /status 仍能看到最后一次状态。"""
        with self.transaction() as conn:
            conn.execute('UPDATE turns SET last_event_at=?,latest=? WHERE id=?', (last_event_at, latest, turn_id))

    def recover(self) -> dict:
        """进程重启：遗留 running 轮次记为 interrupted，遗留 sending 记为 uncertain（不自动重发）。"""
        with self.transaction() as conn:
            now = time.time()
            turns = conn.execute("UPDATE turns SET status='interrupted',finished=? WHERE status='running'",
                                 (now,)).rowcount
            sends = conn.execute("UPDATE sends SET status='uncertain',updated=? WHERE status='sending'",
                                 (now,)).rowcount
            return {'turns': turns, 'sends': sends}

    def finish_turn(self, turn_id: int, *, status: str, raw_text: str | None = None, sent_text: str | None = None,
                    summarized: bool = False, error: str | None = None):
        if status not in TURN_STATUSES - {'running'}:
            raise ValueError('Invalid turn status')
        with self.transaction() as conn:
            if not conn.execute('UPDATE turns SET status=?,raw_text=?,sent_text=?,summarized=?,error=?,finished=? '
                                "WHERE id=? AND status IN ('running','ready')",
                                (status, raw_text, sent_text, int(summarized), error, time.time(), turn_id)).rowcount:
                raise RuntimeError('轮次不在执行中')

    def stage_reply(self, turn_id: int, *, text: str, session_id: str, context: dict, evidence: str = ''):
        """Persist a completed model result before session-config updates or delivery.

        Evidence is required when recovering a result outside the live worker.
        Staged replies survive restart and are delivered without rerunning AI.
        """
        with self.transaction() as conn:
            if conn.execute('SELECT 1 FROM sends WHERE turn_id=?', (turn_id,)).fetchone():
                # Progress/notice is harmless; a possibly sent answer must never be restaged.
                if conn.execute("SELECT 1 FROM sends WHERE turn_id=? AND kind IN ('reply','image','file')", (turn_id,)).fetchone():
                    raise ValueError('该轮已有发送记录，不能重复准备回复')
            changed = conn.execute("UPDATE turns SET status='ready',raw_text=?,session_id=?,delivery_context=?,error=? "
                                   "WHERE id=? AND status='running'",
                                   (text, session_id, json.dumps(context, ensure_ascii=False), evidence or None, turn_id)).rowcount
            if not changed:
                raise ValueError('轮次不在执行中')

    def ready_reply(self, key: str) -> dict | None:
        row = self._one_turn("SELECT * FROM turns WHERE chat_key=? AND status='ready' ORDER BY id LIMIT 1", (key,))
        if row:
            row['delivery_context'] = json.loads(row['delivery_context'])
        return row

    def _one_turn(self, sql: str, args: tuple) -> dict | None:
        with self.transaction(write=False) as conn:
            row = conn.execute(sql, args).fetchone()
            return {**dict(row), 'seqs': json.loads(row['seqs']), 'request_seqs': json.loads(row['request_seqs']),
                    'summarized': bool(row['summarized'])} if row else None

    def turn(self, turn_id: int) -> dict | None:
        return self._one_turn('SELECT * FROM turns WHERE id=?', (turn_id,))

    def retry_delivery_receipts(self, key: str, turn_id: int) -> list[dict]:
        """Actual sends across a task's replay lineage, oldest attempt first.

        Each retry may fail before sending anything. Looking only at its direct
        parent would erase earlier successful delivery and invite duplicates.
        Read one consistent snapshot; reject broken/cross-chat/cyclic provenance
        rather than quietly returning an incomplete delivery history.
        """
        lineage, seen = [], set()
        with self.transaction(write=False) as conn:
            current = turn_id
            while current is not None:
                if current in seen or len(seen) >= 64:
                    raise ValueError('重试任务链循环或超过 64 轮，无法完整核验历史送达')
                seen.add(current)
                row = conn.execute('SELECT chat_key,replay_of FROM turns WHERE id=?', (current,)).fetchone()
                if row is None or row['chat_key'] != key:
                    raise ValueError('重试任务链缺失或不属于当前聊天')
                lineage.append(current)
                current = row['replay_of']
            receipts = []
            for ancestor in reversed(lineage):
                receipts.extend(dict(row) for row in conn.execute(
                    'SELECT id,turn_id,kind,text,status FROM sends WHERE turn_id=? AND chat_key=? ORDER BY id',
                    (ancestor, key)))
        return receipts

    def latest_turn(self, key: str) -> dict | None:
        return self._one_turn('SELECT * FROM turns WHERE chat_key=? ORDER BY id DESC LIMIT 1', (key,))

    def session_initialized(self, key: str, session_id: str) -> bool:
        """Resume proven model sessions, never a preparation-only/cancelled attempt.

        NULL is an older receipt whose provenance predates this distinction;
        preserve its established resume contract rather than invent a reset.
        New attempts explicitly start at 0 and become 1 only on model receipt.
        """
        return self._one_turn('SELECT * FROM turns WHERE chat_key=? AND session_id=? '
                              'AND (model_accepted=1 OR (model_accepted IS NULL AND accepted IS NOT NULL)) LIMIT 1',
                              (key, session_id)) is not None

    def running_turn(self, key: str) -> dict | None:
        return self._one_turn("SELECT * FROM turns WHERE chat_key=? AND status='running'", (key,))

    def last_replied_turn(self, key: str) -> dict | None:
        return self._one_turn("SELECT * FROM turns WHERE chat_key=? AND status='replied' ORDER BY id DESC LIMIT 1",
                              (key,))

    def last_visible_reply(self, key: str) -> dict | None:
        """Latest actually delivered reply, including material-failure replies.

        Task success is not delivery evidence. Never anchor a followup to an
        unsent draft, uncertain segment, operational notice or silent turn.
        Legacy successful turns without any send receipts retain their old contract.
        """
        turn = self._one_turn("SELECT t.* FROM turns t WHERE t.chat_key=? AND EXISTS ("
            "SELECT 1 FROM sends s WHERE s.turn_id=t.id AND s.kind='reply' AND s.status='sent') "
            "ORDER BY (SELECT MAX(s.id) FROM sends s WHERE s.turn_id=t.id AND s.kind='reply' "
            "AND s.status='sent') DESC LIMIT 1", (key,))
        if turn:
            text = ''.join(row['text'] for row in self.sends(turn['id'])
                           if row['kind'] == 'reply' and row['status'] == 'sent')
            return {'id': turn['id'], 'sent_text': text}
        turn = self._one_turn("SELECT t.* FROM turns t WHERE t.chat_key=? AND t.status='replied' "
            "AND trim(COALESCE(t.sent_text,''))!='' AND NOT EXISTS ("
            "SELECT 1 FROM sends s WHERE s.turn_id=t.id) ORDER BY t.id DESC LIMIT 1", (key,))
        return {'id': turn['id'], 'sent_text': turn['sent_text']} if turn else None

    def previous_summary(self, key: str) -> str | None:
        """上一轮已发出的回复若是转述版，返回实际发出的摘要文本。"""
        turn = self.last_replied_turn(key)
        return turn['sent_text'] if turn and turn['summarized'] else None

    # ---- 发送记录 ----
    def begin_send(self, key: str, text: str, *, kind: str, turn_id: int | None = None) -> int:
        if kind not in SEND_KINDS:
            raise ValueError('Invalid send kind')
        with self.transaction() as conn:
            now = time.time()
            return conn.execute("INSERT INTO sends(chat_key,turn_id,kind,text,status,created,updated) "
                                "VALUES(?,?,?,?,'sending',?,?)", (key, turn_id, kind, text, now, now)).lastrowid

    def finish_send(self, send_id: int, status: str, result=None):
        if status not in SEND_STATUSES - {'sending'}:
            raise ValueError('Invalid send status')
        with self.transaction() as conn:
            if not conn.execute("UPDATE sends SET status=?,result=?,updated=? WHERE id=? AND status='sending'",
                                (status, json.dumps(result, ensure_ascii=False, default=str), time.time(),
                                 send_id)).rowcount:
                raise RuntimeError('发送记录不在 sending 状态')

    def sends(self, turn_id: int) -> list[dict]:
        with self.transaction(write=False) as conn:
            return [dict(r) for r in conn.execute('SELECT * FROM sends WHERE turn_id=? ORDER BY id', (turn_id,))]

    def uncertain_sends(self, key: str) -> list[dict]:
        """Unresolved delivery blocks new turns until observed evidence settles it."""
        with self.transaction(write=False) as conn:
            return [dict(r) for r in conn.execute(
                "SELECT * FROM sends WHERE chat_key=? AND status='uncertain' ORDER BY id", (key,))]

    def reconcile_send(self, send_id: int, *, sent: bool, evidence: str) -> dict:
        """Resolve observed delivery without resending anything."""
        if type(sent) is not bool or not evidence.strip():
            raise ValueError('须提供发送事实和核验依据')
        with self.transaction() as conn:
            row = conn.execute('SELECT * FROM sends WHERE id=?', (send_id,)).fetchone()
            if not row or (row['status'] != 'uncertain' and not (
                    sent and row['status'] == 'failed' and row['kind'] in {'image', 'file'})):
                raise ValueError('发送记录不在待核验状态')
            status = 'sent' if sent else 'failed'
            conn.execute('UPDATE sends SET status=?,result=?,updated=? WHERE id=?',
                         (status, json.dumps({'evidence': evidence, 'previous_result': row['result']}, ensure_ascii=False), time.time(), send_id))
            return {'id': send_id, 'status': status}

    def record_operational_notice(self, key: str, *, category: str, message: str):
        if category != 'routine_housekeeping' or not message.strip():
            raise ValueError('Invalid operational notice')
        with self.transaction() as conn:
            conn.execute('INSERT OR IGNORE INTO operational_notes VALUES(?,?,?)', (key, message, time.time()))

    def confirm_delivered_turn(self, turn_id: int, *, evidence: str):
        """Owner confirms a formerly uncertain reply after verifying its complete delivery.

        The entire planned text must have sent receipts, and no delivery may
        remain uncertain. This changes records only and never sends anything.
        """
        if not evidence.strip():
            raise ValueError('须提供完整送达的核验依据')
        with self.transaction() as conn:
            turn = conn.execute('SELECT * FROM turns WHERE id=?', (turn_id,)).fetchone()
            sends = conn.execute('SELECT * FROM sends WHERE turn_id=? ORDER BY id', (turn_id,)).fetchall()
            answers = [r for r in sends if r['kind'] == 'reply']
            compact = lambda text: ''.join((text or '').split())
            expected = turn['sent_text'] if turn else None
            # Historical competing recovery could mark a staged result failed
            # while its original sender completed, before sent_text was saved.
            # Recover only an exact deterministic rendering of that full result;
            # a partial/rewritten reply must still fail this confirmation gate.
            staged_recovery = bool(turn and expected is None and turn['raw_text'] and
                turn['error'] == '回复投递曾被中断；保留原文待核验，不重复发送')
            if staged_recovery:
                from backend.core.messaging.wechat_direct.output import plain_text
                expected = plain_text(turn['raw_text'])
            if (not turn or turn['status'] != 'failed' or not answers
                    or any(r['status'] != 'sent' for r in sends)
                    or not expected or compact(''.join(r['text'] for r in answers)) != compact(expected)):
                raise ValueError('该轮完整投递尚未核验，不能清除失败状态')
            context = json.loads(turn['delivery_context'] or '{}')
            context['delivery_confirmation'] = {'evidence': evidence, 'at': time.time()}
            conn.execute("UPDATE turns SET status='replied',error=NULL,sent_text=?,delivery_context=? WHERE id=?",
                         (expected, json.dumps(context, ensure_ascii=False), turn_id))

    def operational_notices(self, key: str) -> list[dict]:
        with self.transaction(write=False) as conn:
            return [dict(r) for r in conn.execute('SELECT * FROM operational_notes WHERE chat_key=? ORDER BY created', (key,))]

    def delivery_status(self, key: str) -> dict:
        """模型结束与交付完成分开：包含之前轮次仍在排队/待核验的发送，不丢失异步结果。"""
        turn = self.latest_turn(key)
        with self.transaction(write=False) as conn:
            rows = conn.execute("SELECT id,kind,status FROM sends WHERE chat_key=? AND "
                                "(status IN ('sending','uncertain') OR turn_id=?) ORDER BY id",
                                (key, turn['id'] if turn else None)).fetchall()
        pending = [r['id'] for r in rows if r['status'] == 'sending']
        uncertain = [r['id'] for r in rows if r['status'] == 'uncertain']
        failed = [r['id'] for r in rows if r['status'] == 'failed' and r['kind'] in {'reply','image','file'}]
        status = ('uncertain' if uncertain else 'failed' if failed else 'delivering' if pending
                  else turn['status'] if turn else 'idle')
        return {'status': status, 'pending_send_ids': pending, 'uncertain_send_ids': uncertain,
                'failed_send_ids': failed}

    def delivery_context(self, key: str) -> str:
        """只补充会话尚不知道的交付异常，不回灌正常回复和完整发送记录。

        最新被模型接收的任务时间作为已告知边界；未接收的请求可重带，接收后不重复。
        异步附件稍后才失败时，按发送更新时间进入下一次输入，无需重建聊天历史。
        """
        with self.transaction(write=False) as conn:
            since = conn.execute('SELECT COALESCE(MAX(accepted),0) FROM turns WHERE chat_key=?', (key,)).fetchone()[0]
            rows = conn.execute("SELECT id,kind,text,status FROM sends WHERE chat_key=? AND updated>? "
                                "AND kind IN ('reply','image','file') AND (status IN ('failed','uncertain') "
                                "OR (status='sent' AND json_extract(result,'$.previous_result') IS NOT NULL)) ORDER BY id",
                                (key, since)).fetchall()
        lines = []
        for row in rows:
            target = '回复' if row['kind'] == 'reply' else Path(row['text']).name
            state = ('发送失败' if row['status'] == 'failed' else '送达待核验，勿自动重发' if row['status'] == 'uncertain'
                     else '此前失败记录有误，现已核验实际送达，不再补发')
            lines.append(f'{target}：{state}')
        turn = self.latest_turn(key)
        if turn and turn['accepted'] and turn['accepted'] >= since and turn['summarized'] and turn['sent_text']:
            lines.append('工程将上一轮候选压缩后发送，实际内容：' + turn['sent_text'])
        return '[交付变更]\n' + '\n'.join(lines) if lines else ''

    def reply_inputs(self, key: str, text: str | None, *, events_path: Path) -> list[dict]:
        """Recover exact source events of one quoted robot reply, including background attachments.

        A consumed cursor is not a context boundary. Only a unique exact delivered
        reply is linked; unrelated nearby messages never become task dependencies.
        """
        sent = text.strip() if isinstance(text, str) else None
        with self.transaction(write=False) as conn:
            rows = conn.execute('SELECT t.id FROM turns t WHERE t.chat_key=? '
                                "AND t.status IN ('replied','failed') AND ((t.sent_text IS ? AND NOT EXISTS ("
                                "SELECT 1 FROM sends old WHERE old.turn_id=t.id AND old.kind='reply')) OR EXISTS ("
                                "SELECT 1 FROM sends s WHERE s.turn_id=t.id AND s.chat_key=t.chat_key "
                                "AND s.kind='reply' AND s.status='sent' AND trim(s.text) IS ?)) "
                                'ORDER BY t.id DESC LIMIT 2', (key, sent, sent)).fetchall()
        if not rows:
            return []
        if len(rows) != 1:
            raise ValueError('该回复对应多个历史任务，无法唯一恢复原材料')
        return self.turn_input_events(key, rows[0]['id'], events_path=events_path)

    # ---- 持续目标 ----
    def goal(self, key: str) -> dict | None:
        with self.transaction(write=False) as conn:
            row = conn.execute('SELECT * FROM goals WHERE chat_key=?', (key,)).fetchone()
            return dict(row) if row else None

    def set_goal(self, key: str, *, objective: str, next_instruction: str = '', max_rounds: int = 10,
                 interval_seconds: float = 90, anchor_local_id: int | None = None,
                 anchor_seq: int | None = None) -> dict:
        objective = objective.strip()
        if not objective:
            raise ValueError('objective 不能为空')
        if type(max_rounds) is not int or not 1 <= max_rounds <= 50:
            raise ValueError('max_rounds 须在 1..50')
        if not 10 <= float(interval_seconds) <= 3600:
            raise ValueError('interval_seconds 须在 10..3600')
        now = time.time()
        with self.transaction() as conn:
            conn.execute(
                "INSERT INTO goals(chat_key,objective,next_instruction,status,rounds,max_rounds,"
                "interval_seconds,anchor_local_id,anchor_seq,last_queued_at,last_turn_id,created,updated) "
                "VALUES(?,?,?,'active',0,?,?,?,?,0,NULL,?,?) "
                "ON CONFLICT(chat_key) DO UPDATE SET objective=excluded.objective,"
                "next_instruction=excluded.next_instruction,status='active',rounds=0,"
                "max_rounds=excluded.max_rounds,interval_seconds=excluded.interval_seconds,"
                "anchor_local_id=excluded.anchor_local_id,anchor_seq=excluded.anchor_seq,"
                "last_queued_at=0,last_turn_id=NULL,updated=excluded.updated",
                (key, objective, next_instruction.strip(), max_rounds, float(interval_seconds),
                 anchor_local_id, anchor_seq, now, now))
        return self.goal(key)

    def mark_goal_queued(self, key: str, turn_id: int | None = None, *, now: float | None = None) -> None:
        # 调用方与 Worker 共用同一时钟（测试可注入），避免 wall clock 与 monotonic 混用。
        now = time.time() if now is None else float(now)
        with self.transaction() as conn:
            conn.execute('UPDATE goals SET last_queued_at=?,last_turn_id=?,updated=? WHERE chat_key=?',
                         (now, turn_id, now, key))

    def mark_goal_turn(self, key: str, turn_id: int, *, now: float | None = None) -> None:
        now = time.time() if now is None else float(now)
        with self.transaction() as conn:
            conn.execute('UPDATE goals SET last_turn_id=?,updated=? WHERE chat_key=?',
                         (turn_id, now, key))

    def advance_goal(self, key: str) -> dict | None:
        now = time.time()
        with self.transaction() as conn:
            conn.execute('UPDATE goals SET rounds=rounds+1,updated=? WHERE chat_key=?', (now, key))
        return self.goal(key)

    def set_goal_next(self, key: str, next_instruction: str) -> dict | None:
        now = time.time()
        with self.transaction() as conn:
            conn.execute('UPDATE goals SET next_instruction=?,updated=? WHERE chat_key=?',
                         (next_instruction.strip(), now, key))
        return self.goal(key)

    def finish_goal(self, key: str, *, status: str = 'done', reason: str = '') -> dict | None:
        if status not in {'done', 'stopped'}:
            raise ValueError('无效的目标状态')
        now = time.time()
        with self.transaction() as conn:
            conn.execute('UPDATE goals SET status=?,updated=? WHERE chat_key=?', (status, now, key))
        return self.goal(key)

    def chat_status(self, chats: list[dict]) -> list[dict]:
        """Configured direct chats only; archived hook state cannot affect live health."""
        result = []
        for chat in chats:
            turn = self.latest_turn(chat['key'])
            delivery = self.delivery_status(chat['key'])
            pending = self.deferred_wake_status(chat['key'])
            result.append({'key': chat['key'], 'title': chat['title'], 'enabled': chat['enabled'],
                           'turn_id': turn['id'] if turn else None,
                           'turn_started_at': turn['started'] if turn else None,
                           'turn_finished_at': turn['finished'] if turn else None,
                           **delivery,
                           **({'pending_wake': pending} if pending['count'] else {}),
                           'last_error': ('附件或回复发送失败' if delivery['failed_send_ids'] else turn.get('error') if turn else None)})
        return result

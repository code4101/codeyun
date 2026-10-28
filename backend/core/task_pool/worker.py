"""Task-pool attempt helpers: prompt/artifact preparation and recovery decisions.

Pure helpers for the attempt job and supervisor (field names follow the shared
runtime contract: ``session_json`` camelCase, ``attempts_json`` history).
Neither function writes the database or mutates the task it reads.

``prepare_attempt`` writes the exact immutable input, context, receipts and
attempt history to artifact files and returns a compact prompt that points to
them, so nothing is lost to prompt truncation. ``recovery_decision`` decides
what may happen to an interrupted attempt: a live recorded actor always means
``wait`` (never a duplicate writer); everything uncertain means ``attention``.
"""
from __future__ import annotations

import base64
import binascii
import copy
import json
import time
from pathlib import Path

from . import store

MODES = ('fresh', 'resume', 'handoff')
ACTIONS = ('wait', 'resume', 'handoff', 'attention')
PERMANENT_ERRORS = frozenset({'authentication_error', 'permission_denied', 'configuration_error',
                              'missing_cli', 'invalid_report', 'invalid_input'})
MISMATCH = 'session_identity_mismatch'
RECAP_PROGRESS = 4000
REPORT_SCHEMA = {
    'status': 'completed | blocked | failed',
    'summary': '一句话结论（≤400 字）', 'details': '完整说明：做了什么、如何验证、遗留问题',
    'artifacts': [{'kind': 'file | diff | url | note', 'ref': '路径或标识', 'description': '说明'}],
    'receipts': [{'operationId': '操作 ID', 'kind': 'local | external',
                  'status': 'succeeded | failed | unknown', 'evidence': '可核验证据'}],
}


def _write(root: Path, name: str, value) -> str:
    path = root / name
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=1)
    path.write_text(text, encoding='utf-8')
    return str(path)


def _detach_media(value, root: Path, found: list):
    """Copy with inline ``data:`` binaries moved to ``attachments/`` files (referenced, not dropped)."""
    if isinstance(value, dict):
        return {k: _detach_media(v, root, found) for k, v in value.items()}
    if isinstance(value, list):
        return [_detach_media(v, root, found) for v in value]
    if isinstance(value, str) and value.startswith('data:') and ';base64,' in value[:100]:
        mime = value[5:value.index(';')]
        try:
            data = base64.b64decode(value[value.index(',') + 1:], validate=True)
        except (binascii.Error, ValueError):
            return value
        (root / 'attachments').mkdir(exist_ok=True)
        path = root / 'attachments' / f'{len(found) + 1}.{mime.rsplit("/", 1)[-1][:10] or "bin"}'
        path.write_bytes(data)
        found.append({'path': str(path), 'mime': mime, 'bytes': len(data)})
        return {'attachment': str(path), 'mime': mime, 'bytes': len(data)}
    return value


def _session_refs(task) -> tuple[str, list[str]]:
    """(confirmed resumable session ID or '', every earlier session ID in order)."""
    session = task.session_json or {}
    ids = [*session.get('previousSessionIds', [])]
    for attempt in task.attempts_json or []:
        ids += [*attempt.get('previousSessionIds', []), attempt.get('sessionId', '')]
    ids.append(session.get('sessionId', ''))
    ordered = list(dict.fromkeys(i for i in ids if i))
    last = (task.attempts_json or [{}])[-1]
    mismatch = MISMATCH in {last.get('error'), task.error} or (
        session.get('observedSessionId') and session.get('observedSessionId') != session.get('sessionId'))
    confirmed = session.get('sessionId') if session.get('sessionConfirmed') and not mismatch else ''
    return confirmed or '', ordered


def _recap(task, mode: str) -> dict:
    """Actual content of the earlier work (objectives, outputs, receipts, errors), not IDs alone."""
    session = task.session_json or {}
    plan = task.plan_json or {}
    confirmed, previous = _session_refs(task)
    return {
        'mode': mode, 'taskId': task.id, 'title': task.title,
        'objective': {'instructions': plan.get('instructions') or (task.input_json or {}).get('instructions', ''),
                      'acceptance': plan.get('acceptance') or (task.input_json or {}).get('acceptance', '')},
        'resumeSessionId': confirmed if mode == 'resume' else '', 'previousSessionIds': previous,
        'attempts': [{k: a.get(k) for k in store.ATTEMPT_PUBLIC if k in a} for a in task.attempts_json or []],
        'lastProgress': str(session.get('progress', ''))[-RECAP_PROGRESS:],
        'checkpoints': copy.deepcopy(task.checkpoints_json or []),
        'outputs': copy.deepcopy(task.outputs_json or {}),
        'error': task.error, 'attentionReason': task.attention_reason,
    }


def conversation_session(task, root_input=None) -> dict:
    """``context.session`` of a submission root's request (``{}`` for subtasks or first rounds)."""
    if task.kind != 'submission' or (task.root_id and task.root_id != task.id):
        return {}
    request = root_input if root_input is not None else task.input_json
    value = ((request or {}).get('context') or {}).get('session')
    return dict(value) if isinstance(value, dict) else {}


def prepare_attempt(task, *, artifact_dir, root_input=None, context=None, mode=None) -> dict:
    """Write the attempt's full record to ``artifact_dir`` and return the compact prompt bundle.

    Files (exact, never truncated): ``input.json`` (the task's immutable input,
    inline binaries moved to ``attachments/`` refs), ``question.md`` (full
    original text/instructions/acceptance), ``context.json`` (root request,
    caller context such as prior-conversation tasks, accepted upstream
    ``input_artifacts``, plan), ``history.json`` (attempts, checkpoints,
    outputs, errors) and, for resume/handoff, ``recap.json``. The prompt
    names these files, requires reading them in full first, embeds the recap
    and ends with the report schema. ``task`` is only read; an input that no
    longer matches ``input_hash`` raises ``ValueError``.

    Returns ``{taskId, executor, application, attempt, mode, prompt, promptPath,
    artifactDir, files, attachments, inputHash, resumeSessionId,
    previousSessionIds, recap}``.

    A fresh attempt of a follow-up submission root whose request says
    ``context.session.mode == 'resume'`` resumes that conversation session
    (``resumeSessionId``); ``mode == 'new'`` gets a prompt pointing at the old
    session ID and the history in ``context.json``.
    """
    mode = mode or (task.session_json or {}).get('mode') or 'fresh'
    if mode not in MODES:
        raise ValueError(f'未知尝试模式：{mode}')
    original = copy.deepcopy(task.input_json or {})
    if task.input_hash and store.digest(original) != task.input_hash:
        raise ValueError('任务原始输入已变化，拒绝执行')
    resume_id, previous = _session_refs(task)
    if mode == 'resume' and not resume_id:
        raise ValueError('没有已确认且身份一致的会话，不能 resume')
    chat = conversation_session(task, root_input)
    chat_resume = str(chat.get('sessionId') or '') if mode == 'fresh' and chat.get('mode') == 'resume' else ''
    if chat_resume:
        resume_id = chat_resume
    root = Path(artifact_dir)
    root.mkdir(parents=True, exist_ok=True)
    found: list = []
    plan = copy.deepcopy(task.plan_json or {})
    question = '\n\n'.join(f'## {label}\n{text}' for label, text in (
        ('原始问题', original.get('text')), ('执行说明', plan.get('instructions') or original.get('instructions')),
        ('验收标准', plan.get('acceptance') or original.get('acceptance'))) if text)
    files = {
        'input': _write(root, 'input.json', {'taskId': task.id, 'kind': task.kind, 'executor': task.executor,
                                             'title': task.title, 'inputHash': task.input_hash,
                                             'input': _detach_media(original, root, found)}),
        'question': _write(root, 'question.md', question or '(见 input.json)'),
        'context': _write(root, 'context.json', {
            'rootInput': _detach_media(copy.deepcopy(root_input), root, found) if root_input else None,
            'context': copy.deepcopy(context), 'inputArtifacts': copy.deepcopy(task.input_artifacts or []),
            'plan': plan, 'workspace': task.workspace, 'dependsOn': list(task.depends_on or [])}),
        'history': _write(root, 'history.json', {
            'attempts': copy.deepcopy(task.attempts_json or []), 'checkpoints': copy.deepcopy(task.checkpoints_json or []),
            'outputs': copy.deepcopy(task.outputs_json or {}), 'error': task.error,
            'attentionReason': task.attention_reason}),
    }
    recap = _recap(task, mode) if mode != 'fresh' else None
    if recap:
        files['recap'] = _write(root, 'recap.json', recap)
    attempt = (task.session_json or {}).get('attempt') or task.attempt_count
    lines = [f'# 任务 {task.id}：{task.title}',
             f'执行者：{task.executor}；第 {attempt} 次尝试；模式：{mode}。任务 ID 保持不变。',
             '开始工作前，完整读取以下文件（它们是权威全文，未截断；提示里不重复全文）：',
             *(f'- {name}: {path}' for name, path in files.items()),
             *(f'- 附件: {item["path"]} ({item["mime"]}, {item["bytes"]} 字节)' for item in found)]
    if mode == 'resume':
        lines.append(f'你在继续自己的会话 {resume_id}；先核对工作区实际状态再继续。')
    if chat_resume:
        lines.append(f'这是同一对话的追问：你在续跑本对话上一轮的会话 {chat_resume}，之前各轮以该会话记录为准；'
                     '本轮问题见 question.md。')
    elif chat.get('mode') == 'new':
        old = chat.get('previousSessionId') or '（无记录）'
        lines.append(f'这是同一对话的追问，但在新会话中处理；原会话 {old} 不再续跑。'
                     '本对话之前各轮的提问与回复（以文档当前文本为准）见 context.json 的 context.requestContext.history，'
                     '先读作背景，再处理本轮问题。')
    if recap:
        lines += ['## 前序工作回顾（完整内容见 recap.json）',
                  json.dumps({k: recap[k] for k in ('objective', 'previousSessionIds', 'attempts', 'checkpoints',
                                                     'outputs', 'error', 'lastProgress')}, ensure_ascii=False, indent=1)]
    if mode == 'handoff':
        lines.append('你是接手者：前序会话已停止。只信任工作区与回执的真实证据；没有成功/失败回执的外部操作不得重放，报告 blocked。')
    lines += ['## 规则',
              '- 只完成本任务；不得启动其他 agent、子代理或后台任务。需要拆分时报告 blocked 并说明，由规划器拆分。',
              '- 外部（不可逆）操作必须在 receipts 中给出 succeeded/failed/unknown 与证据；不确定就是 unknown。',
              '- 进程结束不等于完成；完成后由验收决定是否接受。',
              '最后只输出一个 JSON 对象（可用 ```json 包裹）：', json.dumps(REPORT_SCHEMA, ensure_ascii=False)]
    prompt = '\n'.join(lines)
    return {'taskId': task.id, 'executor': task.executor, 'application': store.EXECUTORS[task.executor],
            'attempt': attempt, 'mode': mode, 'prompt': prompt, 'promptPath': _write(root, 'prompt.md', prompt),
            'artifactDir': str(root), 'files': files, 'attachments': found, 'inputHash': task.input_hash,
            'resumeSessionId': resume_id if mode == 'resume' or chat_resume else '', 'previousSessionIds': previous,
            'recap': recap}


def process_alive(identity) -> bool:
    """True when ``{pid, created}`` is still that exact process (a reused PID is not alive)."""
    if not isinstance(identity, dict) or not identity.get('pid'):
        return False
    import psutil
    try:
        process = psutil.Process(int(identity['pid']))
        if identity.get('created') is None:
            return True  # Unprovable identity: never assume it is gone.
        return (abs(process.create_time() - float(identity['created'])) <= 1.0
                and process.status() != psutil.STATUS_ZOMBIE)
    except psutil.NoSuchProcess:
        return False
    except psutil.AccessDenied:
        return True


def unresolved_operations(task) -> list[dict]:
    """External operations with an intent/unknown outcome but no succeeded/failed receipt."""
    ops: dict[str, dict] = {}
    for entry in task.checkpoints_json or []:
        op = ops.setdefault(str(entry.get('operationId', '')), {'operationId': entry.get('operationId'),
                                                               'kind': entry.get('kind'), 'state': 'intent'})
        op['kind'] = entry.get('kind') or op['kind']
        if entry.get('phase') == 'receipt' and entry.get('status') in {'succeeded', 'failed'}:
            op['state'] = entry['status']
        elif entry.get('phase') == 'unknown' and op['state'] == 'intent':
            op['state'] = 'unknown'
    return [op for op in ops.values() if op['kind'] != 'local' and op['state'] in {'intent', 'unknown'}]


def recovery_decision(task, *, now=None, is_alive=process_alive) -> dict:
    """What may happen next to an interrupted attempt; pure (reads ``task`` only).

    Returns ``{action: wait|resume|handoff|attention, reason, sessionId,
    previousSessionIds, alive, operations}``. Order: any recorded live
    ``worker``/``child``/``lastChild`` -> ``wait``; no exact stop proof
    (including ``scheduling.stop_proof``'s launching phase without a known
    child, even when a dead worker is recorded),
    deadline, permanent error, unresolved external operation, ``manual``
    policy (the default) or exhausted budgets -> ``attention``. Only
    ``local_reversible`` work resumes its confirmed matching session (up to
    ``resume_limit``) and then hands off (up to ``handoff_limit``) with a
    recap. Counters are not changed here; the scheduler increments them
    when it actually claims the next attempt.
    """
    now = time.time() if now is None else now
    session = task.session_json or {}
    confirmed, previous = _session_refs(task)
    result = {'action': 'attention', 'reason': '', 'sessionId': '', 'previousSessionIds': previous,
              'alive': [], 'operations': []}
    actors = {name: session.get(name) for name in ('worker', 'child', 'lastChild') if session.get(name)}
    result['alive'] = [name for name, identity in actors.items() if is_alive(identity)]
    if result['alive']:
        return {**result, 'action': 'wait', 'reason': 'actor_alive'}
    from .scheduling import stop_proof  # launching without a known child is never proven stopped
    recorded = all(isinstance(i, dict) and i.get('pid') and i.get('created') is not None for i in actors.values())
    if stop_proof(task, is_alive) or (not session.get('stopConfirmedAt') and not (actors and recorded)):
        return {**result, 'reason': 'stop_unproven'}
    last = (task.attempts_json or [{}])[-1]
    error = last.get('error') or task.error or ''
    if task.deadline_at and now >= task.deadline_at:
        return {**result, 'reason': 'deadline'}
    if error in PERMANENT_ERRORS:
        return {**result, 'reason': error}
    result['operations'] = unresolved_operations(task)
    if result['operations']:
        return {**result, 'reason': 'external_outcome_unknown'}
    if (task.plan_json or {}).get('recoveryPolicy', 'manual') != 'local_reversible':
        return {**result, 'reason': 'manual_recovery'}
    if confirmed and task.resume_count < task.resume_limit:
        return {**result, 'action': 'resume', 'reason': error or 'interrupted', 'sessionId': confirmed}
    if task.handoff_count < task.handoff_limit:
        return {**result, 'action': 'handoff', 'reason': error or 'interrupted'}
    return {**result, 'reason': 'recovery_exhausted'}

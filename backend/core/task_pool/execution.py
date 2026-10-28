"""``task-pool.attempt`` Local Job: run one claimed attempt through the public providers.

Order: cancel check -> ``start_attempt`` (binds ``ctx.run_id`` + worker before
any artifact or spawn) -> owner-authorized root request / prior-task context ->
``prepare_attempt`` -> authority manifest + checkpoint CLI rules -> ``launching``
phase -> ``run_native_agent`` (every event: cancel check + ``record_attempt_event``)
-> ``finish_attempt``. The handler never completes, accepts or releases locks.
Fencing/cancel end the job without touching the task; other failures are
sanitized (``missing_cli``/``invalid_input``/``worker_error``) and finished
only while this attempt still owns the task. The nonce is never printed.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from sqlmodel import Session

from . import attempt_state, store, worker

MAX_TURN_SECONDS = 3600
_REPO = Path(__file__).resolve().parents[3]


def _context(db_engine, task) -> tuple[dict | None, dict]:
    """(root request, prior same-conversation tasks with outputs/receipts/errors), owner-filtered."""
    with Session(db_engine) as session:
        root = store.get(session, task.root_id) if task.root_id and task.root_id != task.id else None
        root = root if root is not None and root.owner_id == task.owner_id else None
        request = (root or task).input_json or {}
        priors = []
        # A resumed conversation session already holds the earlier rounds.
        resumed = ((request.get('context') or {}).get('session') or {}).get('mode') == 'resume'
        for prior_id in [] if resumed else (request.get('context') or {}).get('priorTaskIds') or []:
            prior = store.get(session, prior_id)
            if prior is not None and prior.owner_id == task.owner_id:
                priors.append({'taskId': prior.id, 'title': prior.title, 'state': prior.state,
                               'input': prior.input_json, 'outputs': prior.outputs_json,
                               'checkpoints': prior.checkpoints_json, 'error': prior.error,
                               'attentionReason': prior.attention_reason})
    return (root.input_json if root else None), {'priorTasks': priors, 'requestContext': request.get('context')}


def _checkpoint_rules(manifest: Path) -> str:
    command = (f'"{sys.executable}" -c "import sys; sys.path.insert(0, r\'{_REPO}\'); '
               f'from backend.core.task_pool.cli import main; sys.exit(main())" checkpoint --manifest "{manifest}"')
    return '\n'.join([
        '## 操作检查点（必须遵守）',
        f'检查点命令：{command} --operation-id <ID> --kind local|external --phase intent|receipt|unknown '
        '[--status succeeded|failed] [--evidence-file <UTF-8 文本文件>]',
        '- 每个外部（不可逆）写操作之前先记录 --phase intent；命令非零退出或 allowed=false 时不得执行该写操作，报告 blocked。',
        '- 写操作之后立即记录 receipt（succeeded/failed）；结果不确定记录 unknown。'])


def _error_code(exc: Exception) -> str:
    return 'missing_cli' if isinstance(exc, FileNotFoundError) else (
        'invalid_input' if isinstance(exc, ValueError) else 'worker_error')


def run_attempt_job(context, payload: dict, *, native_runner=None, artifact_root=None, lock_root=None) -> dict:
    """Run attempt ``payload = {taskId, attempt, nonce, mode}``; returns the ``finish_attempt`` receipt."""
    task_id, attempt, nonce = str(payload.get('taskId') or ''), int(payload.get('attempt') or 0), str(payload.get('nonce') or '')
    kw = {'db_engine': context.db_engine, 'lock_root': lock_root}
    fenced = {'taskId': task_id, 'attempt': attempt, 'outcome': 'fenced'}
    context.raise_if_cancelled()
    try:
        task = attempt_state.start_attempt(task_id, attempt, nonce, context.run_id, **kw)
    except attempt_state.AttemptFenced:
        return fenced
    try:
        mode = (task.session_json or {}).get('mode') or 'fresh'
        if not task.input_hash or payload.get('mode', mode) != mode:
            raise ValueError('任务输入哈希缺失或模式不一致')
        if artifact_root is None:
            from backend.core.settings import get_settings
            artifact_root = get_settings().data_dir / 'task-pool'
        directory = Path(artifact_root) / str(task.owner_id) / task.id / f'attempt-{attempt}'
        root_input, extra = _context(context.db_engine, task)
        bundle = worker.prepare_attempt(task, artifact_dir=directory, root_input=root_input, context=extra, mode=mode)
        manifest = directory / 'authority.json'
        manifest.write_text(json.dumps({'taskId': task.id, 'attempt': attempt, 'nonce': nonce}), encoding='utf-8')
        remaining = (task.deadline_at - time.time()) if task.deadline_at else MAX_TURN_SECONDS
        if remaining <= 0:
            return attempt_state.finish_attempt(task_id, attempt, nonce, {'ok': False, 'error': 'deadline'}, **kw)

        def on_event(event):
            context.raise_if_cancelled()
            attempt_state.record_attempt_event(task_id, attempt, nonce, event, **kw)

        on_event({'type': 'phase', 'phase': 'launching'})
        from backend.core.agents.native import run_native_agent
        from backend.core.temp_paths import codeyun_temp_root
        reply = (native_runner or run_native_agent)(
            bundle['application'], bundle['prompt'] + '\n\n' + _checkpoint_rules(manifest),
            directory=task.workspace or directory, session_id=bundle['resumeSessionId'],
            resume=bool(bundle['resumeSessionId']), timeout=max(1, int(min(MAX_TURN_SECONDS, remaining))),
            on_event=on_event, log_directory=codeyun_temp_root('task-pool', task.id, f'attempt-{attempt}'))
        return attempt_state.finish_attempt(task_id, attempt, nonce, reply, **kw)
    except attempt_state.AttemptFenced:
        return fenced
    except Exception as exc:
        from backend.core.jobs.local_runtime import LocalJobCancelledError
        if isinstance(exc, LocalJobCancelledError):
            raise
        try:
            return attempt_state.finish_attempt(task_id, attempt, nonce, {'ok': False, 'error': _error_code(exc)}, **kw)
        except attempt_state.AttemptFenced:
            return fenced

"""Tool-capable task-pool planner: reads a structured snapshot, returns a proposal.

The planner never mutates the database or source. ``build_snapshot`` reads the
owner's structured pool (no document scanning); ``write_artifacts`` writes it
into a private artifact directory; ``run_planner`` asks the configured backend
and returns a ``PlannerResult``. Validation and application stay with the
caller (``proposals.validate_proposal`` with ``snapshot['versions']``).

Backends (captured per invocation from ``PlannerConfig``; no global model edits):

- ``cc`` (default) / ``codex``: native CLI with ``tool_profile='read_only'``;
  the agent reads snapshot, receipts and source itself (Read/Glob/Grep, or the
  codex read-only sandbox). The native runner enforces the wall timeout.
- ``ollama`` (manual): a bounded JSON action loop through the public chat
  adapter. The program executes only ``read_task``/``read_file`` inside the
  authorized roots; steps and bytes are capped. A streaming HTTP read timeout
  is not a wall clock, so ``PlannerResult.budget['hardDeadlineSeconds']`` is
  what a supervisor must enforce by stopping the planner job.

A failed or invalid backend reply is an error result; nothing falls back to
another (possibly paid) backend.
"""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from sqlmodel import Session, select

from backend.models import TaskPoolItem

from . import store
from .proposals import PROPOSAL_SCHEMA

NATIVE_APPLICATIONS = {'cc': 'claude', 'codex': 'codex'}
PLANNER_PHASES = {'planning': 'planning', 'verifying': 'verifying'}
MAX_STRING = 20_000
DEADLINE_GRACE = 60


@dataclass(frozen=True)
class PlannerConfig:
    backend: str = store.DEFAULT_PLANNER
    ollama_model: str = ''
    timeout_seconds: int = 900          # native: wall bound enforced by the runner
    ollama_call_timeout: float = 180.0  # one HTTP call's read timeout, not a wall clock
    max_steps: int = 8
    max_read_bytes: int = 200_000
    max_file_bytes: int = 40_000

    def __post_init__(self):
        if self.backend not in store.PLANNER_BACKENDS:
            raise ValueError(f'未知规划后端：{self.backend}')

    @classmethod
    def from_settings(cls, row, **overrides) -> 'PlannerConfig':
        view = store.public_settings(row)
        return cls(backend=view['backend'], ollama_model=view['ollamaModel'], **overrides)

    def budget(self) -> dict:
        """Limits a supervisor needs to bound (and if necessary stop) the planner job."""
        native = self.backend in NATIVE_APPLICATIONS
        return {'backend': self.backend, 'timeoutSeconds': self.timeout_seconds,
                'hardDeadlineSeconds': self.timeout_seconds + DEADLINE_GRACE,
                'wallEnforcedBy': 'native_runner' if native else 'supervisor',
                'maxSteps': None if native else self.max_steps,
                'maxReadBytes': None if native else self.max_read_bytes}


@dataclass
class PlannerResult:
    ok: bool
    backend: str
    proposal: dict | None = None
    error: str = ''
    uncertain: bool = False
    model: str = ''
    session_id: str = ''
    process: dict = field(default_factory=dict)
    permission_denials: list = field(default_factory=list)
    versions: dict = field(default_factory=dict)
    targets: dict = field(default_factory=dict)
    artifact_dir: str = ''
    budget: dict = field(default_factory=dict)
    steps: list = field(default_factory=list)
    started_at: float = 0.0
    finished_at: float = 0.0
    excerpt: str = ''

    def to_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------- snapshot

MAX_TARGETS = 20      # one run; further targets stay queued (``moreTargets``)
MAX_OPEN = 2000       # whole open queue
MAX_RELATED = 1500    # task trees + prerequisite closure of the targets
MAX_CONTEXT = 50      # most recent tasks per same-conversation context


class SnapshotLimitExceeded(ValueError):
    """A deliberate snapshot cap was exceeded; callers surface it, never plan blind."""


def _strip_media(value):
    """Copy of JSON data with inline binaries replaced by a size note; text stays whole."""
    if isinstance(value, dict):
        return {str(k): _strip_media(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_strip_media(v) for v in value]
    if isinstance(value, str) and value.startswith('data:') and ';base64,' in value[:100]:
        return f"[inline data omitted: {value[5:value.index(';')]}, {len(value)} chars]"
    return value


def _bounded(value):
    """Overview copy: long strings cut with an explicit pointer to the full record."""
    if isinstance(value, dict):
        return {str(k): _bounded(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_bounded(v) for v in value]
    if isinstance(value, str) and len(value) > MAX_STRING:
        return value[:MAX_STRING] + f'…[truncated {len(value) - MAX_STRING} chars; read fullRecord]'
    return value


def _brief(task) -> dict:
    return {'id': task.id, 'kind': task.kind, 'title': task.title, 'state': task.state,
            'rootId': task.root_id, 'parentId': task.parent_id, 'dependsOn': list(task.depends_on or []),
            'conversationId': task.conversation_id, 'summary': (task.outputs_json or {}).get('summary', ''),
            'resources': list(task.resources or []), 'version': task.version}


def _detail(task, child_ids: list[str]) -> dict:
    """Full record (immutable input, plan, outputs/receipts, attempts); only binaries omitted."""
    view = store.public(task)
    return _strip_media({**_brief(task), 'executor': task.executor, 'workspace': task.workspace,
                         'documentId': task.document_id, 'roundId': task.round_id,
                         'input': task.input_json or {}, 'inputHash': task.input_hash,
                         'plan': task.plan_json or {}, 'inputArtifacts': list(task.input_artifacts or []),
                         'outputs': task.outputs_json or {}, 'checkpoints': list(task.checkpoints_json or []),
                         'attempts': view['attempts'], 'error': task.error, 'attentionReason': task.attention_reason,
                         'waitReason': task.wait_reason, 'children': child_ids})


def _rows(session, owner_id, *conditions, order=None, limit=None) -> list[TaskPoolItem]:
    query = select(TaskPoolItem).where(TaskPoolItem.owner_id == owner_id, *conditions)
    query = query.order_by(order if order is not None else TaskPoolItem.created_at)
    return list(session.exec(query.limit(limit) if limit else query))


def build_snapshot(session: Session, owner_id: int, target_ids: list[str] | None = None) -> dict:
    """Read-only structured view for one planner run (queries by state and ID, no history cap).

    Targets are the given (or the oldest ``MAX_TARGETS``) tasks in
    ``planning``/``verifying``. ``tasks`` holds full records of the targets,
    their whole task trees, the transitive prerequisite closure (accepted
    outputs/receipts regardless of age) and recent same-conversation context
    (not prerequisites). ``pool`` (every open + related task) and ``versions``
    are what ``validate_proposal`` needs. Exceeded caps raise
    ``SnapshotLimitExceeded``; omitted context is listed in ``omitted``.
    """
    phases = list(PLANNER_PHASES)
    if target_ids is None:
        rows = _rows(session, owner_id, TaskPoolItem.state.in_(phases), limit=MAX_TARGETS + 1)
        more, rows = len(rows) > MAX_TARGETS, rows[:MAX_TARGETS]
    else:
        if len(set(target_ids)) > MAX_TARGETS:
            raise SnapshotLimitExceeded(f'一次规划最多 {MAX_TARGETS} 个目标')
        rows, more = _rows(session, owner_id, TaskPoolItem.id.in_(sorted(set(target_ids)))), False
    targets = {row.id: PLANNER_PHASES[row.state] for row in rows if row.state in PLANNER_PHASES}
    open_rows = _rows(session, owner_id, TaskPoolItem.state.in_(list(store.OPEN)), limit=MAX_OPEN + 1)
    if len(open_rows) > MAX_OPEN:
        raise SnapshotLimitExceeded(f'未结束任务超过 {MAX_OPEN} 个')
    loaded = {row.id: row for row in [*open_rows, *rows]}
    picked = [loaded[tid] for tid in targets]
    tree = _rows(session, owner_id, TaskPoolItem.root_id.in_(sorted({t.root_id for t in picked})),
                 limit=MAX_RELATED + 1)
    related = set(targets) | {row.id for row in tree}
    loaded.update({row.id: row for row in tree})
    omitted = {}
    for conversation in sorted({t.conversation_id for t in picked if t.conversation_id}):
        context = _rows(session, owner_id, TaskPoolItem.conversation_id == conversation,
                        order=TaskPoolItem.created_at.desc(), limit=MAX_CONTEXT + 1)
        if len(context) > MAX_CONTEXT:
            omitted[f'conversation:{conversation}'] = 'older context tasks omitted'
        loaded.update({row.id: row for row in context[:MAX_CONTEXT]})
        related |= {row.id for row in context[:MAX_CONTEXT]}
    frontier = {dep for tid in related for dep in loaded[tid].depends_on or []}
    while frontier - related:
        missing = sorted(frontier - set(loaded))
        if missing:
            loaded.update({row.id: row for row in _rows(session, owner_id, TaskPoolItem.id.in_(missing))})
        new = {dep for dep in frontier - related if dep in loaded}
        if not new:
            break
        related |= new
        if len(related) > MAX_RELATED:
            break
        frontier = {dep for tid in new for dep in loaded[tid].depends_on or []}
    if len(related) > MAX_RELATED:
        raise SnapshotLimitExceeded(f'相关任务超过 {MAX_RELATED} 个')
    kids: dict[str, list[str]] = {}
    for row in sorted(loaded.values(), key=lambda r: r.created_at):
        if row.parent_id:
            kids.setdefault(row.parent_id, []).append(row.id)
    return {
        'ownerId': owner_id, 'createdAt': time.time(), 'targets': targets, 'moreTargets': more,
        'versions': {tid: loaded[tid].version for tid in targets}, 'omitted': omitted,
        'pool': {row.id: {'state': row.state, 'dependsOn': list(row.depends_on or []), 'workspace': row.workspace,
                          'parentId': row.parent_id, 'version': row.version} for row in loaded.values()},
        'tasks': {tid: _detail(loaded[tid], kids.get(tid, [])) for tid in sorted(related)},
        'queue': [_brief(row) for row in open_rows if row.id not in related],
    }


def authorized_roots(snapshot: dict, artifact_dir: str | Path | None = None) -> list[Path]:
    """Directories a planner may read: target workspaces and the artifact dir."""
    roots = [Path(artifact_dir)] if artifact_dir else []
    for tid in snapshot.get('targets', {}):
        workspace = snapshot['tasks'].get(tid, {}).get('workspace')
        if workspace and Path(workspace).is_dir():
            roots.append(Path(workspace))
    unique = {os.path.normcase(os.path.realpath(root)): Path(os.path.realpath(root)) for root in roots}
    return list(unique.values())


def record_text(record: dict) -> str:
    return json.dumps(record, ensure_ascii=False, indent=1)


def write_artifacts(snapshot: dict, artifact_dir: str | Path) -> Path:
    """Full ``tasks/<id>.json`` records plus a bounded ``snapshot.json`` overview pointing to them."""
    root = Path(artifact_dir)
    (root / 'tasks').mkdir(parents=True, exist_ok=True)
    for tid, detail in snapshot['tasks'].items():
        (root / 'tasks' / f'{tid}.json').write_text(record_text(detail), encoding='utf-8')
    overview = {**snapshot, 'tasks': {tid: {**_bounded(detail), 'fullRecord': f'tasks/{tid}.json'}
                                      for tid, detail in snapshot['tasks'].items()}}
    path = root / 'snapshot.json'
    path.write_text(json.dumps(overview, ensure_ascii=False, indent=1), encoding='utf-8')
    return path


# ---------------------------------------------------------------- prompt / reply

RULES = '''规则：
- 只读规划：不得修改任何文件、不得执行任务本身、不得启动其他 Agent；只提出决定，由工程校验后执行。
- planning 目标：execute（自己执行，给出 instructions/acceptance/dependsOn/resources）、split（≤12 个子任务，
  用 ref 互相依赖，可依赖现有任务 ID；父任务在子任务完成后进入验收）或 attention。
- verifying 目标：依据实际证据验收——读取 outputs、checkpoints、receipts、attempts 及工作区实际文件/改动；
  CLI 退出码或“已完成”字样不是证据。证据充分才 accept（给 summary/details 作为最终回答），
  不足时 revise（追加子任务）或 attention。
- 依赖只写真正的前置条件；同一对话的前序任务仅是背景，失败的前序可用后续任务弥补；
  若必须使用仍在运行的前序任务的结果，把它写进 dependsOn。
- resources 用 {"key":"file:<相对路径>|dir:<相对路径>|feature:<名称>|workspace:","mode":"read|write"}；
  不确定时省略（工程按独占整个工作区处理）。
- 外部副作用（发送、付款、部署、远程写入）结果未知时选 attention，不安排自动重放。
- execute/子任务都写 recoveryPolicy：仅当工作只改本地工作区的代码/文档/测试且可回退时写
  local_reversible（中断后可自动续跑/接手）；涉及外部副作用、数据或不确定时写 manual（缺省即 manual）。
- split/revise 的 dependsOn 是整组子任务的前置条件，工程会让每个子任务继承；instructions/acceptance
  超长会被整体拒绝，不会截断。
- 不得读取或打印凭据：.env 及其变体、私钥/证书、.git 内部文件、token/密码文件。
- 每个目标恰好一个决定；不确定或缺事实时 confidence 用 low 或该任务选 attention。'''


def build_prompt(snapshot: dict, artifact_dir: str | Path, *, tool_hint: str) -> str:
    root = Path(artifact_dir)
    targets = [{'taskId': tid, 'phase': phase, 'version': snapshot['versions'][tid],
                'title': snapshot['tasks'][tid]['title'], 'file': str(root / 'tasks' / f'{tid}.json')}
               for tid, phase in snapshot['targets'].items()]
    return f'''你是 CodeYun 任务池的规划器。{tool_hint}
结构化快照：{root / 'snapshot.json'}（pool/queue 为全局队列；其中 tasks 为概览，长文本会截断，完整原文在各自 fullRecord 文件）。
每个目标的 file 是完整记录（含原始提问的全部约束），必须完整阅读后再决定。
本次目标（只对这些任务作决定）：
{json.dumps(targets, ensure_ascii=False, indent=1)}

{RULES}

最后只输出一个符合以下 JSON Schema 的对象，不要其他文字：
{json.dumps(PROPOSAL_SCHEMA, ensure_ascii=False)}'''


_FENCE = re.compile(r'```(?:json)?\s*(\{.*?\})\s*```', re.S)


def parse_proposal(text: str) -> dict:
    """The proposal object in a reply (bare or fenced JSON); raises ValueError."""
    text = str(text or '').strip()
    candidates = [text] + _FENCE.findall(text)
    if '{' in text:
        candidates.append(text[text.index('{'):text.rindex('}') + 1])
    for candidate in candidates:
        try:
            value = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(value, dict) and isinstance(value.get('decisions'), list):
            if value.get('confidence') not in {'high', 'low'}:
                raise ValueError('规划结果缺少有效 confidence')
            return value
    raise ValueError('规划结果不是有效的提案 JSON')


def _finish(result: PlannerResult, text: str) -> PlannerResult:
    result.excerpt = str(text or '')[-2000:]
    try:
        result.proposal = parse_proposal(text)
    except ValueError as exc:
        result.ok, result.error = False, f'invalid_proposal: {exc}'
        return result
    result.uncertain = result.proposal['confidence'] != 'high'
    result.ok = True
    return result


# ---------------------------------------------------------------- backends

def run_planner(snapshot: dict, config: PlannerConfig, *, artifact_dir: str | Path,
                native_runner=None, chat=None, on_event=None, clock=time.monotonic,
                ollama_default=None) -> PlannerResult:
    """Run one planner invocation over ``snapshot``; returns a proposal or an error.

    ``native_runner`` defaults to ``agents.native.run_native_agent`` and
    ``chat`` to ``ai.chat.chat_with_provider`` (injectable for tests).
    ``on_event`` receives native session/process/progress events as they occur.
    An empty Ollama model means the configured local provider default
    (``ollama_default()``), never another backend.
    """
    artifact_dir = Path(artifact_dir)
    write_artifacts(snapshot, artifact_dir)
    result = PlannerResult(ok=False, backend=config.backend, versions=dict(snapshot['versions']),
                           targets=dict(snapshot['targets']), artifact_dir=str(artifact_dir),
                           budget=config.budget(), started_at=time.time())
    if not result.targets:
        result.error = 'no_targets'
    elif config.backend in NATIVE_APPLICATIONS:
        if native_runner is None:
            from backend.core.agents.native import run_native_agent as native_runner
        _run_native(snapshot, config, artifact_dir, result, native_runner, on_event)
    else:
        if chat is None:
            from backend.core.ai.chat import chat_with_provider as chat
        _run_ollama(snapshot, config, artifact_dir, result, chat, clock,
                    config.ollama_model or (ollama_default or configured_ollama_model)())
    result.finished_at = time.time()
    return result


def _run_native(snapshot, config, artifact_dir, result, runner, on_event):
    application = NATIVE_APPLICATIONS[config.backend]
    roots = authorized_roots(snapshot, artifact_dir)
    directory = roots[1] if len(roots) > 1 else roots[0]
    hint = ('用 Read/Glob/Grep 读取快照、任务记录、回执和工作区源码。' if application == 'claude'
            else '在只读沙箱中读取快照、任务记录、回执和工作区源码。')

    def event(item):
        if item.get('type') == 'session' and item.get('session_id'):
            result.session_id = str(item['session_id'])
        if item.get('type') == 'process' and item.get('identity'):
            result.process = dict(item['identity'])
        if on_event:
            on_event(item)

    reply = runner(application, build_prompt(snapshot, artifact_dir, tool_hint=hint), directory=directory,
                   timeout=config.timeout_seconds, on_event=event, log_directory=artifact_dir / 'native',
                   tool_profile='read_only',
                   read_dirs=tuple(root for root in roots if root != directory) if application == 'claude' else ())
    result.session_id = str(reply.get('session_id') or result.session_id)
    result.permission_denials = list(reply.get('permission_denials') or [])
    if not reply.get('ok'):
        result.error = f"native_error: {reply.get('error') or 'unknown'}"
        result.excerpt = str(reply.get('text') or '')[-2000:]
        return result
    return _finish(result, reply.get('text', ''))


OLLAMA_TOOLS = '''每次回复只输出一个 JSON 对象，三选一：
{"tool":"read_task","taskId":"<任务 ID>","offset":0}           分页读取一个任务的完整记录
{"tool":"read_file","path":"<工作区相对或绝对路径>","offset":0}  分页读取授权目录中的文件
{"tool":"final","proposal":{...最终提案...}}
读取结果含 total/truncated/nextOffset；truncated 为 true 时内容不完整，需用 nextOffset 继续读。
没有其他工具，不能写入或运行命令；凭据文件（.env、私钥、.git 内部）一律拒绝读取。'''

_KEY_PREFIXES = ('id_rsa', 'id_dsa', 'id_ecdsa', 'id_ed25519')
_KEY_SUFFIXES = ('.pem', '.key', '.p12', '.pfx', '.jks', '.keystore', '.ppk')
_SECRET_NAMES = {'.netrc', '.pgpass', '.npmrc', '.pypirc', '.git-credentials', 'credentials', 'credentials.json'}


def is_credential_path(path: str | Path) -> bool:
    """Accidental-credential guard: .env variants, private keys, token files, .git internals."""
    parts = [part.casefold() for part in Path(path).parts]
    name = parts[-1] if parts else ''
    return ('.git' in parts or name == '.env' or name.startswith('.env.') or name.endswith('.env')
            or name.startswith(_KEY_PREFIXES) or name.endswith(_KEY_SUFFIXES) or name in _SECRET_NAMES)


def _within(path: str, root: Path) -> bool:
    try:
        return os.path.commonpath([os.path.normcase(path), os.path.normcase(str(root))]) == os.path.normcase(str(root))
    except ValueError:  # Different drives.
        return False


class ReadTools:
    """Program-executed paged read-only tools for the Ollama loop, under authorized roots.

    Budget units: characters for task records, bytes for files. Every page
    reports ``offset/total/truncated/nextOffset``; a cut page is never complete.
    """

    def __init__(self, snapshot: dict, roots: list[Path], config: PlannerConfig):
        self.snapshot, self.roots, self.config = snapshot, roots, config
        self.base = roots[1] if len(roots) > 1 else roots[0]
        self.remaining = config.max_read_bytes

    def _page(self, data, offset: int, total: int) -> dict:
        data = data[:min(self.config.max_file_bytes, self.remaining)]
        self.remaining -= len(data)
        end = offset + len(data)
        content = data.decode('utf-8', errors='replace') if isinstance(data, bytes) else data
        return {'ok': True, 'offset': offset, 'total': total, 'truncated': end < total,
                'nextOffset': end if end < total else None, 'content': content}

    def run(self, action: dict) -> dict:
        if self.remaining <= 0:
            return {'ok': False, 'error': '读取预算已用尽；未读内容视为未知，请降低置信度或选 attention'}
        offset = max(int(action.get('offset') or 0), 0)
        if action.get('tool') == 'read_task':
            task_id = str(action.get('taskId') or '')
            record = self.snapshot['tasks'].get(task_id) or self.snapshot['pool'].get(task_id)
            if record is None:
                return {'ok': False, 'error': f'未知任务：{task_id}'}
            text = record_text(record)
            return self._page(text[offset:], offset, len(text))
        if action.get('tool') == 'read_file':
            raw = Path(str(action.get('path') or ''))
            real = os.path.realpath(raw if raw.is_absolute() else self.base / raw)
            if is_credential_path(raw) or is_credential_path(real):
                return {'ok': False, 'error': '拒绝读取凭据或 .git 内部文件'}
            if not any(_within(real, root) for root in self.roots):
                return {'ok': False, 'error': '路径不在授权目录内'}
            if not os.path.isfile(real):
                return {'ok': False, 'error': '不是文件'}
            with open(real, 'rb') as handle:
                handle.seek(offset)
                data = handle.read(self.config.max_file_bytes)
            return self._page(data, offset, os.path.getsize(real))
        return {'ok': False, 'error': f"不支持的工具：{action.get('tool')}"}


def configured_ollama_model() -> str:
    """Default model of the public configured local Ollama provider (same as the UI)."""
    from backend.core.ai.chat import get_ai_provider
    try:
        return str(get_ai_provider('ollama').default_model or '')
    except Exception:
        return ''


def _run_ollama(snapshot, config, artifact_dir, result, chat, clock, model):
    result.model = model
    if not model:
        result.error = 'ollama_model_missing'
        return result
    tools = ReadTools(snapshot, authorized_roots(snapshot, artifact_dir), config)
    records = {tid: record_text(snapshot['tasks'][tid]) for tid in snapshot['targets']}
    needed = sum(len(text) for text in records.values())
    if needed > config.max_read_bytes:
        # Never plan from a cut request: the omitted tail may hold constraints.
        result.error, result.uncertain = 'input_exceeds_read_budget', True
        return result
    tools.remaining -= needed
    hint = ('通过下述工具请求读取其他任务记录或授权目录（快照目录、目标工作区）中的文件。\n' + OLLAMA_TOOLS
            + '\n目标任务的完整记录（已全部提供）：\n' + '\n'.join(records.values()))
    messages = [{'role': 'user', 'content': build_prompt(snapshot, artifact_dir, tool_hint=hint)}]
    deadline = clock() + config.timeout_seconds
    for _ in range(config.max_steps):
        remaining = deadline - clock()
        if remaining <= 0:
            result.error = 'planner_deadline_exceeded'
            return result
        try:
            # Per-call read timeout only; the wall clock is ``deadline`` plus the supervisor.
            reply = chat(provider_id='ollama', model=model, messages=list(messages),
                         response_format='json', temperature=0,
                         timeout_seconds=min(config.ollama_call_timeout, remaining))
        except Exception as exc:  # Provider failure is an error, never a fallback.
            result.error = f'provider_error: {type(exc).__name__}: {str(exc)[:300]}'
            return result
        if clock() > deadline:
            result.error = 'planner_deadline_exceeded'
            return result
        content = str(reply.get('content') or '')
        result.model = str(reply.get('model') or model)
        try:
            action = json.loads(content)
        except ValueError:
            action = None
        if isinstance(action, dict) and 'tool' in action and action.get('tool') != 'final':
            try:
                output = tools.run(action)
            except (ValueError, TypeError, OSError) as exc:
                output = {'ok': False, 'error': f'工具参数或读取失败：{type(exc).__name__}'}
            result.steps.append({'tool': str(action.get('tool'))[:40],
                                 'arg': str(action.get('taskId') or action.get('path') or '')[:300],
                                 'ok': output['ok'], 'chars': len(output.get('content', '')),
                                 'truncated': bool(output.get('truncated'))})
            messages += [{'role': 'assistant', 'content': content},
                         {'role': 'user', 'content': '工具结果：' + json.dumps(output, ensure_ascii=False)}]
            continue
        if isinstance(action, dict) and action.get('tool') == 'final':
            content = json.dumps(action.get('proposal'), ensure_ascii=False)
        return _finish(result, content)
    result.error = 'planner_step_budget_exhausted'
    return result

"""Cross-process resource leases for cooperating tasks, independent of business.

Each grant defaults to five minutes and expires without a cleanup worker. A
holder may reset the deadline to its grant duration from now during the last
minute. Renew through explicit calls or confirmed progress, never a background
heartbeat. WeChat execution resources may request a longer grant; desktop GUI
keeps the five-minute ceiling. Native desktop focus and clipboard share DESKTOP_GUI_RESOURCE. Check
ownership before each GUI action. An OS call already underway cannot be revoked.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import time
import uuid

from filelock import FileLock

from backend.core.settings import get_settings

DESKTOP_GUI_RESOURCE = 'gui:desktop:local'
LEASE_SECONDS = 300
EXECUTION_LEASE_SECONDS = 900
RENEW_WINDOW_SECONDS = 60


def lease_ceiling(resource: str) -> int:
    """Long-running chat turns may hold their own execution lease longer."""
    return EXECUTION_LEASE_SECONDS if resource.startswith('wechat:execution:') else LEASE_SECONDS
# A session that runs several GUI scripts acquires once via the CLI and exports
# the token here; hold_resource then reuses that grant instead of releasing the
# desktop between scripts, so another session cannot interleave (night14).
SESSION_TOKEN_ENV = 'CODEYUN_GUI_LEASE_TOKEN'
SESSION_TAG_ENV = 'CODEYUN_SESSION_ID'


class LeaseError(RuntimeError):
    def __init__(self, code: str, holder: str | None = None):
        self.code = code
        self.holder = holder
        super().__init__(code if holder is None else f'{code}: held by {holder}')


def holder_identity(owner: str) -> str:
    """Owner text tagged with session and process so busy errors name the holder."""
    session = os.environ.get(SESSION_TAG_ENV, '').strip()
    tag = f'pid{os.getpid()}' + (f':session={session}' if session else '')
    return owner if tag in owner else f'{owner}@{tag}'


class ResourceLeaseStore:
    """One short file mutex protects each resource's atomic state transitions.

    Use it for ownership transitions and short local commits. Random tokens
    identify individual grants and guard commits, releases and renewals even
    when successive grants have the same owner name. The generation orders the
    grants for diagnostics or storage that can enforce monotonic writes itself.
    """
    def __init__(self, root: Path | None = None, *, clock=time.time):
        self.root = Path(root) if root is not None else get_settings().data_dir / 'runtime' / 'resource-leases'
        self.clock = clock

    @contextmanager
    def _state(self, resource: str):
        if not isinstance(resource, str) or not re.fullmatch(r'[A-Za-z0-9:_./-]{1,200}', resource):
            raise ValueError('resource must be an identifier using letters, digits, colon, underscore, dot, slash or hyphen')
        self.root.mkdir(parents=True, exist_ok=True)
        path = self.root / (hashlib.sha256(resource.encode()).hexdigest() + '.json')
        with FileLock(str(path.with_suffix('.lock')), timeout=5):
            state = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {'resource': resource, 'generation': 0}
            original = dict(state)
            yield state
            # Failed transitions never publish state. Tokens persist across API,
            # worker and CLI processes; a process crash cannot leave a partial JSON.
            if state != original:
                temp = path.with_suffix('.tmp')
                temp.write_text(json.dumps(state, ensure_ascii=False), encoding='utf-8')
                temp.replace(path)

    def _view(self, state: dict, now: float, *, credentials: bool = False) -> dict:
        remaining = max(0, state.get('expires_at', 0) - now)
        result = {k: v for k, v in state.items() if k != 'token'}
        result.update(active=bool(state.get('token')) and remaining > 0,
                      remaining_seconds=remaining,
                      renewable=bool(state.get('token')) and 0 < remaining <= RENEW_WINDOW_SECONDS)
        if credentials:
            result['token'] = state['token']
        return result

    def status(self, resource: str) -> dict:
        """Inspect occupancy; expired grants have no ownership and expose no token."""
        with self._state(resource) as state:
            return self._view(state, self.clock())

    def acquire(self, resource: str, owner: str, *, ttl_seconds: int = LEASE_SECONDS) -> dict:
        """Grant a bounded duration or reject a live holder with resource_busy."""
        ceiling = lease_ceiling(resource)
        if not isinstance(owner, str) or not owner.strip() or len(owner) > 200:
            raise ValueError('owner must identify the task in at most 200 characters')
        if type(ttl_seconds) is not int or not 1 <= ttl_seconds <= ceiling:
            raise ValueError(f'ttl_seconds must be an integer between 1 and {ceiling}')
        with self._state(resource) as state:
            now = self.clock()
            if state.get('token') and state['expires_at'] > now:
                raise LeaseError('resource_busy', state.get('owner'))
            state.update(owner=owner, token=uuid.uuid4().hex,
                         generation=state['generation'] + 1,
                         acquired_at=now, expires_at=now + ttl_seconds, ttl_seconds=ttl_seconds)
            return self._view(state, now, credentials=True)

    def _require(self, state: dict, token: str, now: float) -> None:
        if not token or state.get('token') != token:
            raise LeaseError('not_owner')
        if state['expires_at'] <= now:
            raise LeaseError('lease_expired')

    def check(self, resource: str, token: str) -> dict:
        """Executor gate before a GUI action; expired ownership fails closed."""
        with self._state(resource) as state:
            now = self.clock()
            self._require(state, token, now)
            return self._view(state, now)

    def renew(self, resource: str, token: str, *, on_progress: bool = False) -> dict:
        """Reset the deadline near expiry. Progress checkpoints may be called early."""
        with self._state(resource) as state:
            now = self.clock()
            self._require(state, token, now)
            if state['expires_at'] - now > RENEW_WINDOW_SECONDS:
                if not on_progress:
                    raise LeaseError('renewal_too_early')
            else:
                state['expires_at'] = now + state.get('ttl_seconds', LEASE_SECONDS)
            return self._view(state, now, credentials=True)

    @contextmanager
    def fence(self, resource: str, token: str):
        """Protect a short local commit against concurrent expiry/takeover.

        Ownership is checked at entry. A successor waits until the local commit
        finishes even if the lease expires during it. Keep the body bounded and
        avoid calling other lease methods for this resource inside it. For GUI
        or network effects, reserve a durable intent here before executing outside
        the fence. Recover uncertain intents using the destination's evidence.
        """
        with self._state(resource) as state:
            self._require(state, token, self.clock())
            yield

    def release(self, resource: str, token: str) -> bool:
        """Only this grant can release; stale cleanup cannot clear a successor."""
        with self._state(resource) as state:
            if not token or state.get('token') != token:
                return False
            state.pop('token')
            state['expires_at'] = 0
            return True


@dataclass(frozen=True)
class ResourceLease:
    store: ResourceLeaseStore
    resource: str
    token: str

    def check(self) -> dict:
        return self.store.check(self.resource, self.token)

    def renew(self) -> dict:
        return self.store.renew(self.resource, self.token)

    def progress(self) -> dict:
        """Confirm ownership at a completed work step and renew near expiry."""
        return self.store.renew(self.resource, self.token, on_progress=True)

    def fence(self):
        return self.store.fence(self.resource, self.token)

    def lost(self) -> bool:
        """Interruption predicate for long executors; no implicit renewal."""
        try:
            self.check()
            return False
        except LeaseError:
            return True

    def instructions(self) -> str:
        return (f'工程已取得通用GUI租约，resource={self.resource}，token={self.token}。'
                '不得另行申请同一资源。每个GUI动作前通过下列CLI的check核验持有权；'
                'check失败或任务中断立即停止GUI。默认5分钟有效，仅剩余时间<=60秒且>0时，'
                '若仍需操作由你显式调用renew，到期时间重置为当前时刻后5分钟。禁止后台自动续租。'
                f'核验命令：uv run python scripts/runtime/resource_lease.py check --resource {self.resource} --token {self.token}。'
                f'续期命令：uv run python scripts/runtime/resource_lease.py renew --resource {self.resource} --token {self.token}。此CLI只管理锁，不执行GUI；'
                '锁命令是允许的基础设施操作。结束后由工程释放租约。')


_held: ContextVar[tuple[ResourceLease, ...]] = ContextVar('resource_leases_held', default=())


def held_lease(resource: str) -> ResourceLease | None:
    """The innermost lease held by this task's execution context, if any."""
    return next((lease for lease in reversed(_held.get()) if lease.resource == resource), None)


def require_held(resource: str) -> ResourceLease:
    """Executor gate: fail closed unless this execution context holds a grant.

    Raises ``LeaseError('lease_required')`` when no hold_resource is active in
    this context, else whatever ``check`` raises (expired, replaced).
    """
    lease = held_lease(resource)
    if lease is None:
        raise LeaseError('lease_required')
    lease.check()
    return lease


@contextmanager
def hold_resource(resource: str, owner: str, *, wait_seconds: float = 30,
                  stop_event=None, store: ResourceLeaseStore | None = None,
                  ttl_seconds: int = LEASE_SECONDS):
    """Acquire a bounded lease, release on exit, never automatically renew.

    Callers propagate check/renew credentials to the actual GUI executor and use
    lease.lost as its interruption predicate. Independent resources stay parallel.
    """
    if wait_seconds < 0:
        raise ValueError('wait_seconds must be nonnegative')
    store = store or ResourceLeaseStore()
    session_token = os.environ.get(SESSION_TOKEN_ENV, '').strip() if resource == DESKTOP_GUI_RESOURCE else ''
    if session_token:
        # Reuse the session grant; it fails closed (not_owner/expired) rather
        # than silently acquiring, and is released by its CLI owner, not here.
        lease = ResourceLease(store, resource, session_token)
        lease.check()
        with _pushed(lease):
            yield lease
        return
    owner = holder_identity(owner)
    deadline = time.monotonic() + wait_seconds
    while True:
        if stop_event is not None and stop_event.is_set():
            raise InterruptedError('Resource acquisition cancelled')
        try:
            grant = store.acquire(resource, owner, ttl_seconds=ttl_seconds)
            break
        except LeaseError as exc:
            if exc.code != 'resource_busy' or time.monotonic() >= deadline:
                raise
            if stop_event is not None:
                stop_event.wait(0.1)
            else:
                time.sleep(0.1)
    lease = ResourceLease(store, resource, grant['token'])
    try:
        with _pushed(lease):
            yield lease
    finally:
        store.release(resource, lease.token)


@contextmanager
def _pushed(lease: ResourceLease):
    context_token = _held.set((*_held.get(), lease))
    try:
        yield
    finally:
        _held.reset(context_token)

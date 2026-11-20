"""Bounded account monitoring after inference keys have been disabled.

Never rewrite billed history to zero. Compare the account's actual cumulative
usage with the shutdown baseline and fail monitoring if new charges appear.
"""
import datetime as dt
import json

from filelock import FileLock


def retirement_path():
    from backend.core.ai.providers.hahamodel_usage import get_hahamodel_snapshot_path
    return get_hahamodel_snapshot_path().with_name('hahamodel_retirement.json')


def read_retirement_monitor() -> dict:
    path = retirement_path()
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}


def _save(value):
    path = retirement_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    temporary.replace(path)


def start_retirement_monitor(*, days=7, now=None) -> dict:
    """Start once from a successful account observation, preserving the baseline."""
    from backend.core.ai.providers.hahamodel_usage import load_hahamodel_snapshot
    if days <= 0:
        raise ValueError('监控天数必须大于零')
    current = (now or dt.datetime.now()).astimezone()
    snapshot = load_hahamodel_snapshot()
    payload = snapshot.get('payload') or {}
    if not payload.get('available') or payload.get('source') != 'account':
        raise ValueError('停用监控需要有效的账户累计用量，不能使用单 Key 计数')
    path = retirement_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(path.with_suffix('.lock')), timeout=5):
        saved = read_retirement_monitor()
        if saved:
            return saved
        saved = dict(started_at=current.isoformat(), until=(current + dt.timedelta(days=days)).isoformat(),
                     baseline_observed_at=snapshot['observed_at'], baseline_used_total=payload['used_total'],
                     status='awaiting_confirmation', observations=[])
        _save(saved)
        return saved


def monitor_expired(now) -> bool:
    saved = read_retirement_monitor()
    return bool(saved and now >= dt.datetime.fromisoformat(saved['until']))


def record_retirement_observation(payload, now):
    if not retirement_path().exists():
        return
    with FileLock(str(retirement_path().with_suffix('.lock')), timeout=5):
        saved = read_retirement_monitor()
        if payload.get('source') != 'account':
            raise ValueError('停用后的账户监控不接受单 Key 计数')
        # Account snapshots retain four decimal places. Any new billed unit
        # visible at that precision matters, not just charges above one cent.
        delta = round(float(payload['used_total']) - saved['baseline_used_total'], 4)
        saved['status'] = 'unexpected_usage' if delta > 0 else 'counter_reset' if delta < 0 else 'zero_usage'
        saved['observations'] = (saved.get('observations', []) + [
            dict(observed_at=now.isoformat(), used_total=payload['used_total'], delta_since_shutdown=delta)
        ])[-200:]
        _save(saved)
        if saved['status'] == 'unexpected_usage':
            raise RuntimeError(f'hahamodel 停用后新增消耗 ${delta:.4f}，请检查仍在使用的入口')
        if saved['status'] == 'counter_reset':
            raise RuntimeError('hahamodel 账户累计用量下降，无法确认停用后零消耗，请核对账户')

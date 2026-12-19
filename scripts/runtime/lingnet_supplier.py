"""灵网供应管理。只处理明确绑定的供应，保留模型、队列顺序、归档与暂停状态。

uv run python scripts/runtime/lingnet_supplier.py
uv run python scripts/runtime/lingnet_supplier.py switch go1 go2 --to go3
uv run python scripts/runtime/lingnet_supplier.py switch go3 --to go2 --only session queue --apply
uv run python scripts/runtime/lingnet_supplier.py history
uv run python scripts/runtime/lingnet_supplier.py restore <记录号> --apply

记录只保存受影响的资源编号及运行选项。恢复按原绑定逐项还原，不能用一次反向
批量替换代替，因为多个来源可能已合并到同一供应。运行中的请求等待自然结束。
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import re
import sys
from uuid import uuid4

import httpx

ROOT = Path(__file__).resolve().parents[2]
KINDS = ('route', 'app', 'bench', 'folder', 'session', 'queue')


def alias(row):
    if row.get('provider') == 'opencode-go':
        match = re.search(r'\bgo\s*(\d+)\b', row['label'], re.I)
        if match:
            return 'go' + match[1]
    return row['id']


def resolve(resources, name):
    if name in resources:
        return name
    hits = [rid for rid, row in resources.items()
            if name.casefold() in (alias(row).casefold(), row['label'].casefold())]
    if len(hits) != 1:
        raise ValueError(f'供应不存在或名称不唯一，请使用完整 ID：{name}')
    return hits[0]


def identity(row):
    return tuple(row.get(key) for key in ('kind', 'ai', 'id', 'item'))


def resources_of(row):
    if row['kind'] == 'route':
        return {rid for cell in row['value'].values() for rid in cell}
    return {row['value']}


def plan(rows, sources, target, kinds):
    changes = []
    for row in rows:
        if row['kind'] not in kinds or not sources.intersection(resources_of(row)):
            continue
        after = target
        if row['kind'] == 'route':
            after = {ai: list(dict.fromkeys(target if rid in sources else rid for rid in ids))
                     for ai, ids in row['value'].items()}
        if row['value'] != after:
            changes.append({**row, 'after': after})
    return changes


def restore_plan(rows, journal):
    current = {identity(r): r for r in rows}
    changes, skipped = [], Counter()
    for previous in journal:
        row = current.get(identity(previous))
        if not row:
            skipped['已完成或已移除'] += 1
        elif row['value'] == previous['value']:
            continue
        elif row != expected_after(previous):
            skipped['后续已修改'] += 1
        else:
            changes.append({**row, 'after': previous['value']})
    return changes, skipped


def expected_after(change):
    row = change.copy()
    row['value'] = row.pop('after')
    return row


def read_receipt(path):
    return [json.loads(line) for line in path.read_text(encoding='utf8').splitlines()]


class Bindings:
    """通过资源宿主和运行器公开接口合并绑定，只传递资源 ID。"""

    def __init__(self, client):
        from backend.core.runtime.lingnet_combinations import combination_manager
        self.client = client
        self.manager = combination_manager()
        resources, error = self.manager.resources()
        if error:
            raise RuntimeError(error)
        self.resources = {x['id']: x for x in resources}

    def snapshot(self):
        from backend.core.ai.resource_service import list_ai_apps
        from backend.standard.bench.store import list_agents
        response = self.client.get('supplier-bindings')
        response.raise_for_status()
        data = response.json()
        self.catalog = {(x['ai'], x['resource']): x['catalog'] for x in data['suppliers']}
        ids = {(x['ai'], x['id']): x['resource'] for x in data['suppliers']}
        rows = [dict(kind='route', id=model, value=cells) for model, cells in self.manager.route_cells().items()]
        for kind, items in [('app', list_ai_apps()), ('bench', list_agents())]:
            for x in items:
                if x.get('resource') and x.get('enabled', True):
                    rows.append(dict(kind=kind, id=x['id'], ai=x['harness'], model=x['model'], value=x['resource']))
        self.held = Counter()
        for kind, group in [('folder', 'folders'), ('session', 'sessions'), ('queue', 'queue')]:
            for item in data[group]:
                rid = ids.get((item['ai'], item.get('supplier')))
                if not rid:
                    continue
                if kind == 'queue' and (item['state'] != 'pending' or item['paused']):
                    self.held[rid] += 1
                    continue
                row = {key: item.get(key) for key in ('ai', 'id', 'model', 'effort', 'item')}
                rows.append(dict(row, kind=kind, value=rid))
        return rows

    def validate(self, rows, changes):
        sessions = {(x['ai'], x['id']): x.get('after', x['value'])
                    for x in [*rows, *changes] if x['kind'] == 'session'}
        errors = set()
        for change in changes:
            kind = change['kind']
            if kind == 'route':
                targets = {rid for ai, ids in change['after'].items() for rid in ids
                           if rid not in change['value'].get(ai, [])}
            else:
                targets = {change['after']}
            for rid in targets:
                resource = self.resources.get(rid)
                if not resource or resource.get('disabled'):
                    errors.add(f'{rid} 不可用')
                    continue
                if self.quota.get(rid) == 'exhausted':
                    errors.add(f'{rid} 额度已耗尽')
                if kind == 'route':
                    from lingnet.combos import family_of, resource_family_enabled
                    from lingnet.model_identity import canonical_model
                    route = change['id']
                    if not any((('@' + family_of(m) == route) if route.startswith('@') else canonical_model(m) == route)
                               and resource_family_enabled(resource, canonical_model(m)) for m in resource['models']):
                        errors.add(f'{rid} 未启用 {route}')
                    for h in self.manager.harnesses(versions=False):
                        if rid in change['after'].get(h['id'], []) and self.manager.check(resource, h)['status'] != 'ok':
                            errors.add(f"{rid} 不支持 {h['id']} 的协议")
                    continue
                model = change.get('model')
                if kind in ('session', 'folder', 'queue'):
                    catalog = self.catalog.get((change['ai'], rid))
                    if not catalog:
                        errors.add(f"{change['ai']} 未配置 {rid}")
                    elif model and model not in catalog['models']:
                        errors.add(f'{rid} 不提供 {model}')
                    elif change.get('effort'):
                        default = model or catalog.get('defaultModel')
                        levels = catalog.get('modelEfforts', {}).get(default, {}).get('efforts', catalog.get('efforts', []))
                        if change['effort'] not in levels:
                            errors.add(f"{rid} 的 {default} 不支持 {change['effort']}")
                elif model and model not in resource['models']:
                    errors.add(f'{rid} 不提供 {model}')
                if kind == 'queue' and (not model or sessions.get((change['ai'], change['id'])) != rid):
                    errors.add('待发消息须与会话一起切换，且必须已指定模型')
        return sorted(errors)

    def write(self, change):
        from backend.core.ai.resource_service import save_ai_app
        from backend.standard.bench.store import switch_agent_resource
        kind, key, before, after = (change[k] for k in ('kind', 'id', 'value', 'after'))
        if kind == 'route':
            self.manager.set_route(key, after, expected=before)
        elif kind == 'app':
            save_ai_app(key, dict(harness=change['ai'], model=change['model'], resource=after),
                        expected_resource=before)
        elif kind == 'bench':
            switch_agent_resource(key, before, after, change['model'])
        else:
            payload = {k: v for k, v in change.items() if k not in ('value', 'after')}
            response = self.client.put('supplier-bindings', json={**payload, 'from': before, 'to': after})
            if not response.is_success:
                raise RuntimeError(f"{kind} {key}：{response.json().get('detail', response.status_code)}")


def execute(store, args, directory, lease):
    from backend.core.ai.providers.opencode_usage import opencode_go_resource_quota_state
    rows = store.snapshot()
    store.quota = {rid: (opencode_go_resource_quota_state(rid) or {}).get('state', '-')
                   for rid, r in store.resources.items() if r.get('provider') == 'opencode-go'}
    if args.action in (None, 'list'):
        for rid, r in store.resources.items():
            counts = Counter(x['kind'] for x in rows if rid in resources_of(x))
            if counts or any(key[1] == rid for key in store.catalog) or rid in store.quota:
                state = 'disabled' if r.get('disabled') else store.quota.get(rid, '-')
                print(alias(r), r['label'], state, dict(counts), '运行中或暂停', store.held[rid], rid)
        return 0
    if args.action == 'switch':
        sources = {resolve(store.resources, name) for name in args.sources}
        target = resolve(store.resources, args.to)
        changes = plan(rows, sources - {target}, target, args.only)
        print('目标', target, '保留运行中或暂停', sum(store.held[x] for x in sources))
    else:
        if not re.fullmatch(r'\d{8}-\d{6}-[0-9a-f]{8}', args.receipt):
            raise ValueError('记录号格式不正确')
        receipt = read_receipt(directory / (args.receipt + '.jsonl'))
        changes, skipped = restore_plan(rows, receipt)
        print('恢复时跳过', dict(skipped))
    print('计划', dict(Counter(c['kind'] for c in changes)))
    if args.details:
        for change in changes:
            print(json.dumps(change, ensure_ascii=False))
    errors = store.validate(rows, changes)
    if errors:
        print(*errors, sep='\n')
        return 2
    if not changes or not args.apply:
        print('无需变更' if not changes else '仅预览，执行请加 --apply')
        return 0
    directory.mkdir(parents=True, exist_ok=True)
    receipt_id = datetime.now().strftime('%Y%m%d-%H%M%S-') + uuid4().hex[:8]
    path = directory / (receipt_id + '.jsonl')
    with lease.fence():
        path.touch(exist_ok=False)
    print('恢复记录', receipt_id, flush=True)
    for change in changes:
        lease.progress()
        # 每次写入前记录意图。若进程在回执前退出，恢复时仍会核对现场。
        with lease.fence(), path.open('a', encoding='utf8') as f:
            print(json.dumps(change, ensure_ascii=False), file=f)
        store.write(change)
    actual = {identity(row): row for row in store.snapshot()}
    for change in changes:
        key = identity(change)
        if change['kind'] == 'queue' and key not in actual:
            continue
        if actual.get(key) != expected_after(change):
            raise RuntimeError(f'回读不一致：{key}')
    print('已切换并核验', len(changes))
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    actions = parser.add_subparsers(dest='action')
    actions.add_parser('list')
    actions.add_parser('history')
    switch = actions.add_parser('switch')
    switch.add_argument('sources', nargs='+')
    switch.add_argument('--to', required=True)
    switch.add_argument('--only', nargs='+', choices=KINDS, default=KINDS)
    restore = actions.add_parser('restore')
    restore.add_argument('receipt')
    for p in (switch, restore):
        p.add_argument('--apply', action='store_true')
        p.add_argument('--details', action='store_true')
    args = parser.parse_args()
    sys.path[:0] = [str(ROOT), str(ROOT.parent / 'xlproject' / 'src')]
    import xlproject.loadenv  # noqa: F401
    from backend.core.access.auth import create_local_owner_session
    from backend.core.runtime.lingnet_service import ORIGIN, MOUNT
    from backend.core.runtime.resource_leases import hold_resource
    from backend.core.settings import get_settings
    directory = get_settings().data_dir / 'lingnet' / 'supplier-switches'
    if args.action == 'history':
        for file in sorted(directory.glob('*.jsonl'), reverse=True):
            entries = read_receipt(file)
            print(file.stem, dict(Counter(row['kind'] for row in entries)))
        return 0
    with hold_resource('lingnet:supplier-switch', 'lingnet-supplier', wait_seconds=0) as lease:
        token = create_local_owner_session(username='code4101', expires_minutes=10)['access_token']
        with httpx.Client(base_url=ORIGIN + MOUNT + '/api/', trust_env=False, timeout=45,
                          headers={'Authorization': 'Bearer ' + token}) as client:
            return execute(Bindings(client), args, directory, lease)


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (RuntimeError, ValueError, OSError, httpx.HTTPError) as exc:
        sys.exit(str(exc))

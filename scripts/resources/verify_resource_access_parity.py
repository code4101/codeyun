"""Read-only check: existing resource grants resolve the same under the legacy and unified resolvers.

Legacy (catalog / note_docs before the unified resolver): the first of the caller's
``user:<id>`` / ``anonymous`` grants decides. Unified: backend.core.access.resource_access.
Owners are left out (both give 管理); superusers are reported separately because the
unified model intentionally lets them manage every resource.

    uv run python scripts/resources/verify_resource_access_parity.py [--database sqlite:///copy.db]
"""
from __future__ import annotations

import sys as _sys
from pathlib import Path as _Path
_repo_root = str(_Path(__file__).resolve().parents[2])
if _repo_root not in _sys.path:
    _sys.path.insert(0, _repo_root)


import argparse
import sys
from collections import Counter

from sqlmodel import Session, create_engine, select

from backend.core.access import resource_access as access
from backend.models import ResourceAccessGrant, User


def legacy_role(grants: dict[str, str], user: User | None) -> str | None:
    for key in ([f'user:{user.id}'] if user else []) + ['anonymous']:
        if key in grants:
            return access.normalize_role(grants[key]) or 'deny'
    return None


def normalize(role: str | None) -> str:
    return 'none' if role in (None, 'deny') else role


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--database', help='SQLAlchemy URL; defaults to the configured CodeYun database')
    args = parser.parse_args()
    if args.database:
        engine = create_engine(args.database)
    else:
        from backend.db import engine
    with Session(engine) as session:
        rows = session.exec(select(ResourceAccessGrant)).all()
        users = session.exec(select(User)).all()
    resources: dict[tuple[str, str], list[ResourceAccessGrant]] = {}
    for row in rows:
        resources.setdefault((row.resource_type, row.resource_id), []).append(row)
    regular = [user for user in users if not user.is_superuser]
    mismatches, checks, superuser_changes = [], Counter(), 0
    for (kind, rid), grants in resources.items():
        legacy = {row.subject_key: row.role for row in grants}
        unified = access.row_grants(grants)
        for caller in [None, *regular]:
            old, new = normalize(legacy_role(legacy, caller)), normalize(access.resolve_role(unified, caller))
            checks[kind] += 1
            if old != new:
                mismatches.append((kind, rid, caller.username if caller else '游客', old, new))
        superuser_changes += sum(1 for user in users if user.is_superuser
                                 and normalize(legacy_role(legacy, user)) != 'manager')
    print(f'grants={len(rows)} resources={len(resources)} with_capabilities={sum(r.capabilities is not None for r in rows)}')
    print('checks per type:', dict(checks))
    print(f'mismatches={len(mismatches)}')
    for item in mismatches[:50]:
        print('  ', item)
    print(f'superuser now manages (intended): {superuser_changes} resource×superuser pairs')
    return 1 if mismatches else 0


if __name__ == '__main__':
    sys.exit(main())

"""Batch move of PG graphs to object storage (migration stage 10).

uv run python -m backend.core.project_graph.storage_migrate --dry-run
uv run python -m backend.core.project_graph.storage_migrate [--only ID ...] [--limit N] [--resume] [--report PATH]

Each graph goes through the same provider function as
POST /files/{id}/storage/migrate (idempotent, CAS-fenced, round-trip verified,
original PRG kept as export template / rollback basis). One graph per
transaction: a failure is recorded and the run continues. ``--dry-run`` is
read-only (the stage-1 audit: limits and PRG round trip), it stores nothing.
``--resume`` skips graphs the existing report already lists as migrated.
To rehearse, point CODEYUN_DATA_DIR at a copy of the data directory.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

from sqlmodel import Session, select

from backend.core.collaboration.objects import ObjectHead
from backend.models import GraphResource


def default_report() -> Path:
    from backend.core.temp_paths import codeyun_temp_root
    return codeyun_temp_root('pg-migrate') / 'report.json'


def candidates(session: Session, only: list[int] | None) -> list[int]:
    query = select(GraphResource.id).where(GraphResource.kind == 'document', GraphResource.deleted == False)  # noqa: E712
    if only:
        query = query.where(GraphResource.id.in_(only))
    return list(session.exec(query.order_by(GraphResource.id)).all())


def load_report(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (FileNotFoundError, ValueError):
        return {'graphs': {}}


def save_report(path: Path, report: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.part')
    temporary.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
    temporary.replace(path)  # Written after every graph, so an interrupted run resumes.


def migrate_one(engine, resource_id: int, dry_run: bool) -> dict[str, Any]:
    from fastapi import HTTPException
    with Session(engine) as session:
        entry = session.get(GraphResource, resource_id)
        if session.get(ObjectHead, resource_id) is not None:
            return {'status': 'already', 'revision': entry.revision}
        if not entry.content:
            return {'status': 'skipped', 'reason': '空文件'}
        if dry_run:
            from backend.core.project_graph.storage_audit import audit_graph
            row = audit_graph(resource_id, entry.content, None)
            ok = row.get('migratable') and row.get('roundTrip') == 'ok'
            return {'status': 'would-migrate' if ok else 'would-fail', 'audit': row}
        from backend.api.project_graph_collaboration import migrate_graph
        try:
            result = asyncio.run(migrate_graph(session, resource_id))
        except HTTPException as exc:
            session.rollback()
            return {'status': 'failed', 'code': exc.status_code, 'reason': str(exc.detail)}
        return {'status': 'migrated' if result.get('migrated') else 'already', **result}


def run(engine, *, dry_run=False, only=None, limit=None, resume=False, report_path: Path | None = None) -> dict[str, Any]:
    report_path = report_path or default_report()
    report = load_report(report_path) if resume else {'graphs': {}}
    report.update({'dryRun': dry_run, 'startedAt': time.strftime('%Y-%m-%d %H:%M:%S')})
    with Session(engine) as session:
        ids = candidates(session, only)
    done = 0
    for resource_id in ids:
        previous = report['graphs'].get(str(resource_id), {})
        if resume and previous.get('status') in ('migrated', 'already'):
            continue
        if limit is not None and done >= limit:
            break
        report['graphs'][str(resource_id)] = migrate_one(engine, resource_id, dry_run)
        done += 1
        save_report(report_path, report)
    statuses = [row['status'] for row in report['graphs'].values()]
    report['summary'] = {status: statuses.count(status) for status in sorted(set(statuses))}
    report['finishedAt'] = time.strftime('%Y-%m-%d %H:%M:%S')
    save_report(report_path, report)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='PG 导图批量迁移到对象存储')
    parser.add_argument('--dry-run', action='store_true', help='只读演练：统计与往返校验，不写任何数据')
    parser.add_argument('--only', type=int, action='append', help='只处理这些文件 ID（可重复）')
    parser.add_argument('--limit', type=int, help='本次最多处理的图数')
    parser.add_argument('--resume', action='store_true', help='沿用已有报告，跳过已迁移的图')
    parser.add_argument('--report', type=Path, help='报告路径，默认 %%TEMP%%\\codeyun\\pg-migrate\\report.json')
    args = parser.parse_args(argv)
    from backend.db import engine
    report = run(engine, dry_run=args.dry_run, only=args.only, limit=args.limit, resume=args.resume,
                 report_path=args.report)
    print(json.dumps(report['summary'], ensure_ascii=False))
    return 1 if report['summary'].get('failed') or report['summary'].get('would-fail') else 0


if __name__ == '__main__':
    sys.exit(main())

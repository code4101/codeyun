from __future__ import annotations

"""Stable daily report API; projection generations never own sending or scheduling.

Each call captures one generation. Imports of these functions remain valid;
load/contract failures retain the last good generation, execution is not retried.
Ranking identities and theme contracts remain stable dependencies.
"""
from datetime import date
from typing import Any, Mapping, Sequence
from backend.core.fanxiu.activity.ranking_lifecycle import RankingActivityIdentity
from backend.core.services.local_functions import LocalFunctions


def pending_report_retry_minutes(report: Mapping[str, Any]) -> int:
    return _projection.call("pending_report_retry_minutes", report)


def resolve_ranking_identity(
    raw: Mapping[str, Any],
    identities: Sequence[RankingActivityIdentity] | None = None,
) -> RankingActivityIdentity | None:
    return _projection.call("resolve_ranking_identity", raw, identities)


def build_daily_activity_report(
    plan: Mapping[str, Any],
    theme_plan: Mapping[str, Any],
    *,
    business_date: date | None = None,
) -> dict[str, Any]:
    return _projection.call("build_daily_activity_report", plan, theme_plan, business_date=business_date)


_projection = LocalFunctions(
    "backend/core/fanxiu/activity/daily_activity_projection.py",
    {fn.__name__: fn for fn in (pending_report_retry_minutes, resolve_ranking_identity, build_daily_activity_report)},
)
_projection.snapshot()

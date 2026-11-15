from __future__ import annotations

"""Durable checkpoint store for the shared ranking lifecycle Job."""

from datetime import datetime
from copy import deepcopy
import hashlib
from pathlib import Path
import time
from typing import Any, Iterable, Mapping

from sqlalchemy import update, delete
from sqlalchemy.engine import Engine
from sqlmodel import Session, select

from backend.core.fanxiu.activity.ranking_lifecycle import (
    BEAST_ABYSS_FORMAL_KIND,
    RankingCheckpoint,
    RankingOccurrence,
)
from backend.models import FanxiuRankingLifecycleCheckpoint


TERMINAL_CHECKPOINT_STATUSES = frozenset({"completed", "retained", "unavailable"})


def ranking_checkpoint_result_is_terminal(checkpoint_kind: str, status: str, result: Mapping[str, Any] | None) -> bool:
    """An explicitly unfinished Beast formal target remains an obligation.

    Historical bounded-round receipts used retained/achieved=False. Preserve
    those receipts and consumed batches, but never suppress the next formal
    attempt because of that invalid completion marker. Unavailable and other
    checkpoint families retain their own terminal semantics.
    """
    return (status in TERMINAL_CHECKPOINT_STATUSES and not (
        checkpoint_kind == BEAST_ABYSS_FORMAL_KIND
        and status in {"completed", "retained"}
        and (result or {}).get("achieved") is False))


def read_ranking_occurrence_isolation(session: Session, occurrence: RankingOccurrence) -> dict | None:
    """Read an exact occurrence's audit boundary; it never proves game success."""
    rows = list_ranking_checkpoint_rows(session, instance_keys=[occurrence.instance_key])
    markers = [(row.evidence or {}).get("occurrence_isolation") for row in rows]
    markers = [marker for marker in markers if marker]
    if not markers:
        return None
    marker = markers[0]
    if (any(item != marker for item in markers)
            or marker.get("instance_key") != occurrence.instance_key
            or marker.get("runtime_id") != occurrence.runtime_id
            or marker.get("status") != "expired_unknown"):
        raise RuntimeError("榜单实例隔离证据身份冲突")
    return deepcopy(marker)


def isolate_expired_magic_invasion_batch(
    session: Session, *, occurrence: RankingOccurrence, batch_id: str,
    now: datetime, reason: str, evidence_path: str,
) -> dict:
    """Terminalize an expired occurrence's unresolved obligation, never its effect.

    The original pending batch, resource baseline, measurements and reward
    receipts remain intact. Only this exact occurrence is fenced from further
    game actions. Other Jobs and later occurrences remain independent. A fresh
    world observation is still required by Scheduler before global handback.
    All sibling receipts change atomically under optimistic compare-and-set;
    repeating the same isolation returns its original audit marker unchanged.
    """
    if (occurrence.activity_type != "magic-invasion" or occurrence.family != "gameplay_rank"
            or now.tzinfo is None or occurrence.end_at.tzinfo is None
            or now <= occurrence.end_at or not batch_id or not reason.strip() or not evidence_path.strip()):
        raise ValueError("隔离需要已结束的精确魔道实例、批次和审计证据")
    rows = list_ranking_checkpoint_rows(session, instance_keys=[occurrence.instance_key])
    owners = []
    for row in rows:
        if row.runtime_id != occurrence.runtime_id or row.activity_id != occurrence.activity_id:
            raise RuntimeError("魔道隔离实例身份冲突")
        ledger = (row.evidence or {}).get("magic_invasion_reward_batches") or {}
        pending = ledger.get("pending_batch") or {}
        if pending:
            if ledger.get("occurrence_id") != occurrence.runtime_id or pending.get("batch_id") != batch_id:
                raise RuntimeError("魔道隔离未命中唯一待结批次")
            owners.append(row)
    if len(owners) != 1:
        raise RuntimeError("魔道隔离缺少唯一待结批次证据")
    existing = read_ranking_occurrence_isolation(session, occurrence)
    if existing:
        if existing.get("batch_id") != batch_id:
            raise RuntimeError("魔道隔离批次冲突")
        return existing
    proof = Path(evidence_path).resolve(strict=True)
    proof_hash = hashlib.sha256(proof.read_bytes()).hexdigest()
    pending = owners[0].evidence["magic_invasion_reward_batches"]["pending_batch"]
    marker = {
        "status": "expired_unknown", "outcome": "unknown", "achieved": False,
        "instance_key": occurrence.instance_key, "runtime_id": occurrence.runtime_id,
        "activity_id": occurrence.activity_id, "batch_id": batch_id,
        "requested_exorcisms": pending["requested_exorcisms"],
        "end_at": occurrence.end_at.isoformat(), "isolated_at": now.isoformat(),
        "reason": reason, "evidence_path": str(proof), "evidence_sha256": proof_hash,
        "replay_allowed": False, "claim_allowed": False,
    }
    try:
        for row in rows:
            original = deepcopy(row.evidence or {})
            evidence = {**original, "occurrence_isolation": marker}
            evidence["isolation_previous_terminal"] = {
                "status": row.status, "result": deepcopy(row.result), "message": row.message,
                "retry_at": row.retry_at, "completed_at": row.completed_at,
                "attempt_count": row.attempt_count, "updated_at": row.updated_at,
            }
            if row.id == owners[0].id:
                ledger = deepcopy(evidence["magic_invasion_reward_batches"])
                ledger["status"] = "expired_unknown"
                evidence["magic_invasion_reward_batches"] = ledger
            values = {"evidence": evidence, "updated_at": time.time()}
            if row.status not in TERMINAL_CHECKPOINT_STATUSES:
                values.update(status="retained", retry_at="", completed_at=now.isoformat(),
                              message="过期魔道批次结果未知，已隔离；禁止重放或据此领取",
                              result={"status": "retained", "outcome": "expired_unknown",
                                      "achieved": False, "isolation": marker})
            changed = session.exec(update(FanxiuRankingLifecycleCheckpoint).where(
                FanxiuRankingLifecycleCheckpoint.id == row.id,
                FanxiuRankingLifecycleCheckpoint.updated_at == row.updated_at,
                FanxiuRankingLifecycleCheckpoint.evidence == original,
            ).values(**values).execution_options(synchronize_session=False))
            if changed.rowcount != 1:
                raise RuntimeError("魔道隔离期间批次证据发生变化")
        session.commit()
        session.expire_all()
    except BaseException:
        session.rollback()
        raise
    return read_ranking_occurrence_isolation(session, occurrence)


def ensure_ranking_lifecycle_checkpoint_table(bind: Engine) -> None:
    FanxiuRankingLifecycleCheckpoint.__table__.create(bind, checkfirst=True)


def completed_ranking_checkpoint_keys(
    session: Session,
    *,
    family: str | None = None,
) -> set[tuple[str, str, str]]:
    statement = select(FanxiuRankingLifecycleCheckpoint).where(
        FanxiuRankingLifecycleCheckpoint.status.in_(TERMINAL_CHECKPOINT_STATUSES)
    )
    if family is not None:
        statement = statement.where(FanxiuRankingLifecycleCheckpoint.family == family)
    rows = session.exec(statement).all()
    return {
        (row.instance_key, row.checkpoint_kind, row.business_date)
        for row in rows
        if ranking_checkpoint_result_is_terminal(row.checkpoint_kind, row.status, row.result)
    }


def ranking_checkpoint_retry_times(
    session: Session,
    *,
    family: str | None = None,
) -> tuple[datetime, ...]:
    return tuple(ranking_checkpoint_retry_schedule(session, family=family).values())


def ranking_checkpoint_retry_schedule(
    session: Session, *, family: str | None = None,
) -> dict[tuple[str, str, str], datetime]:
    """Return retry clocks with their exact durable checkpoint identities.

    A sibling's backoff must not postpone an unattempted period task goal.
    Terminal rows and malformed/naive clocks retain the legacy exclusion.
    """
    result: dict[tuple[str, str, str], datetime] = {}
    statement = select(FanxiuRankingLifecycleCheckpoint).where(
        FanxiuRankingLifecycleCheckpoint.retry_at != "",
        FanxiuRankingLifecycleCheckpoint.status.notin_(TERMINAL_CHECKPOINT_STATUSES),
    )
    if family is not None:
        statement = statement.where(FanxiuRankingLifecycleCheckpoint.family == family)
    rows = session.exec(statement).all()
    for row in rows:
        try:
            value = datetime.fromisoformat(row.retry_at)
        except ValueError:
            continue
        if value.tzinfo is not None:
            result[(row.instance_key, row.checkpoint_kind, row.business_date)] = value
    return result


def clear_terminal_ranking_checkpoint_retries(
    session: Session, *, family: str | None = None,
) -> int:
    """Clear legacy retry clocks on already-terminal business receipts.

    Completion evidence and attempt counts stay intact; unfinished obligations
    retain their retry clocks. Repeated maintenance calls are idempotent.
    """
    statement = select(FanxiuRankingLifecycleCheckpoint).where(
        FanxiuRankingLifecycleCheckpoint.status.in_(TERMINAL_CHECKPOINT_STATUSES),
        FanxiuRankingLifecycleCheckpoint.retry_at != "",
    )
    if family is not None:
        statement = statement.where(FanxiuRankingLifecycleCheckpoint.family == family)
    rows = session.exec(statement).all()
    for row in rows:
        row.retry_at = ""
        row.updated_at = time.time()
        session.add(row)
    if rows:
        session.commit()
    return len(rows)


def record_ranking_checkpoint_result(
    session: Session,
    checkpoint: RankingCheckpoint,
    *,
    status: str,
    message: str = "",
    result: Mapping[str, Any] | None = None,
    evidence: Mapping[str, Any] | None = None,
    retry_at: datetime | None = None,
    completed_at: datetime | None = None,
) -> FanxiuRankingLifecycleCheckpoint:
    """Insert or update one exact checkpoint without touching siblings."""

    normalized = str(status or "").strip().lower()
    allowed = {*TERMINAL_CHECKPOINT_STATUSES, "pending", "blocked", "error"}
    if normalized not in allowed:
        raise ValueError(f"未知榜单 checkpoint 状态：{status}")
    if normalized in TERMINAL_CHECKPOINT_STATUSES and not ranking_checkpoint_result_is_terminal(
        checkpoint.checkpoint_kind, normalized, result
    ):
        raise ValueError("兽渊正式目标明确未完成，必须记录 pending 和重试时间，不能关闭 checkpoint")
    if retry_at is not None and retry_at.tzinfo is None:
        raise ValueError("榜单 checkpoint retry_at 必须带时区")
    if completed_at is not None and completed_at.tzinfo is None:
        raise ValueError("榜单 checkpoint completed_at 必须带时区")
    row = session.exec(
        select(FanxiuRankingLifecycleCheckpoint).where(
            FanxiuRankingLifecycleCheckpoint.instance_key
            == checkpoint.instance_key,
            FanxiuRankingLifecycleCheckpoint.checkpoint_kind
            == checkpoint.checkpoint_kind,
            FanxiuRankingLifecycleCheckpoint.business_date
            == checkpoint.business_date,
        )
    ).first()
    if row is None:
        row = FanxiuRankingLifecycleCheckpoint(
            activity_type=checkpoint.activity_type,
            family=checkpoint.family,
            instance_key=checkpoint.instance_key,
            runtime_id=checkpoint.runtime_id,
            activity_id=checkpoint.activity_id,
            checkpoint_kind=checkpoint.checkpoint_kind,
            business_date=checkpoint.business_date,
            due_at=checkpoint.due_at.isoformat(timespec="seconds"),
        )
    row.status = normalized
    row.attempt_count = int(row.attempt_count or 0) + 1
    row.retry_at = (
        retry_at.isoformat(timespec="seconds")
        if retry_at is not None and normalized not in TERMINAL_CHECKPOINT_STATUSES
        else ""
    )
    row.completed_at = (
        (completed_at or datetime.now().astimezone()).isoformat(timespec="seconds")
        if normalized in TERMINAL_CHECKPOINT_STATUSES
        else ""
    )
    row.message = str(message or "")
    row.result = dict(result or {})
    if evidence is not None:
        row.evidence = dict(evidence)
    row.updated_at = time.time()
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def reopen_failed_ranking_checkpoint(
    session: Session,
    *,
    instance_key: str,
    checkpoint_kind: str,
    business_date: str,
    occurrence: "RankingOccurrence | None" = None,
    now: datetime | None = None,
) -> FanxiuRankingLifecycleCheckpoint:
    """Reopen one technical failure without recording a new attempt.

    Two paths qualify:

    * the legacy retry-budget/error marker (unchanged); and
    * an ``activity_out_of_effective_dates`` terminal that the caller proves is
      still open by passing the real Runtime ``occurrence`` and ``now``.  The
      occurrence must match this row's ``instance_key``/``runtime_id``/
      ``activity_id`` and satisfy ``prepare_at <= now <= close_at``. Resource
      daily reconciliation also requires the scoring end date not to have
      passed. A future start waits for start_at rather than expiring.

    Completed, retained and genuine business-unavailable outcomes are
    protected.  The caller still owns scheduling the family Job; this function
    never touches the Scheduler or game.  Attempt history, result and evidence
    remain intact, and the update stays a compare-and-swap on ``updated_at``.
    """

    row = session.exec(
        select(FanxiuRankingLifecycleCheckpoint).where(
            FanxiuRankingLifecycleCheckpoint.instance_key == instance_key,
            FanxiuRankingLifecycleCheckpoint.checkpoint_kind == checkpoint_kind,
            FanxiuRankingLifecycleCheckpoint.business_date == business_date,
        )
    ).one_or_none()
    if row is None:
        raise ValueError("Ranking checkpoint does not exist")
    result = dict(row.result or {})
    legacy_failure = bool(result.get("error_type")) or (
        result.get("terminal_reason") == "implicit_retry_budget_exhausted"
    )
    if legacy_failure:
        qualifies = row.status == "unavailable"
    else:
        qualifies = (
            row.status == "unavailable"
            and result.get("terminal_reason") == "activity_out_of_effective_dates"
            and _occurrence_proves_open(row, occurrence=occurrence, now=now)
        )
    if not qualifies:
        raise ValueError("Only legacy technical-unavailable checkpoints can be reopened")
    changed = session.exec(
        update(FanxiuRankingLifecycleCheckpoint)
        .where(
            FanxiuRankingLifecycleCheckpoint.id == row.id,
            FanxiuRankingLifecycleCheckpoint.status == "unavailable",
            FanxiuRankingLifecycleCheckpoint.updated_at == row.updated_at,
        )
        .values(status="error", completed_at="", retry_at="", updated_at=time.time())
        .execution_options(synchronize_session=False)
    )
    if changed.rowcount != 1:
        session.rollback()
        raise RuntimeError("Ranking checkpoint changed while reopening; refresh before retry")
    session.commit()
    session.refresh(row)
    return row


def reopen_incomplete_ranking_checkpoint(
    session: Session, *, instance_key: str, business_date: str,
    occurrence: RankingOccurrence, now: datetime,
) -> FanxiuRankingLifecycleCheckpoint:
    """Repair a false daily-reconcile completion while its occurrence is open.

    Only a recorded incomplete required ranking scope qualifies. Resource-use
    and reward checkpoints are never replayed, and the old receipt is retained
    as evidence. CAS prevents overwriting another attempt's result.
    """
    from .exchange_activity_registry import get_exchange_activity_spec

    row = session.exec(select(FanxiuRankingLifecycleCheckpoint).where(
        FanxiuRankingLifecycleCheckpoint.instance_key == instance_key,
        FanxiuRankingLifecycleCheckpoint.checkpoint_kind == "daily_reconcile",
        FanxiuRankingLifecycleCheckpoint.business_date == business_date,
    )).one_or_none()
    if row is None or row.family != "resource_rank" or row.status not in {"completed", "retained"}:
        raise ValueError("仅允许修复资源榜日常对账的错误完成凭证")
    scopes = (dict(row.result or {}).get("facts") or {}).get("scopes") or {}
    required = [s.scope for s in get_exchange_activity_spec(row.activity_type).rank_scopes if s.required]
    if not _occurrence_proves_open(row, occurrence=occurrence, now=now) or not any(
        scopes.get(scope, {}).get("complete") is False for scope in required
    ):
        raise ValueError("本期已关闭或完成凭证未证明必需榜单不完整")
    changed = session.exec(update(FanxiuRankingLifecycleCheckpoint).where(
        FanxiuRankingLifecycleCheckpoint.id == row.id,
        FanxiuRankingLifecycleCheckpoint.status == row.status,
        FanxiuRankingLifecycleCheckpoint.updated_at == row.updated_at,
    ).values(status="error", completed_at="", retry_at="",
             message="必需榜单不完整，已撤销错误完成凭证并等待正式对账",
             updated_at=time.time()).execution_options(synchronize_session=False))
    if changed.rowcount != 1:
        session.rollback()
        raise RuntimeError("对账凭证已变化，请重新核对后修复")
    session.commit()
    session.refresh(row)
    return row


def _occurrence_proves_open(
    row: FanxiuRankingLifecycleCheckpoint,
    *,
    occurrence: "RankingOccurrence | None",
    now: datetime | None,
) -> bool:
    """Whether the supplied Runtime occurrence proves this row is still open."""

    if occurrence is None or now is None or now.tzinfo is None:
        return False
    if (
        str(occurrence.instance_key) != str(row.instance_key)
        or str(occurrence.runtime_id) != str(row.runtime_id)
        or int(occurrence.activity_id) != int(row.activity_id)
    ):
        return False
    if row.family == "resource_rank" and row.checkpoint_kind == "daily_reconcile":
        # Resource collectors close after the scoring date, even if the shared
        # settlement panel remains visible. Match reconciliation's terminal rule.
        if now.date() > occurrence.end_at.date():
            return False
    return occurrence.prepare_at <= now <= occurrence.close_at


def ranking_checkpoint_evidence(
    session: Session,
    checkpoint: RankingCheckpoint,
) -> dict[str, Any]:
    row = session.exec(
        select(FanxiuRankingLifecycleCheckpoint).where(
            FanxiuRankingLifecycleCheckpoint.instance_key == checkpoint.instance_key,
            FanxiuRankingLifecycleCheckpoint.checkpoint_kind == checkpoint.checkpoint_kind,
            FanxiuRankingLifecycleCheckpoint.business_date == checkpoint.business_date,
        )
    ).first()
    return dict(row.evidence or {}) if row is not None else {}


def record_ranking_checkpoint_evidence(
    session: Session,
    checkpoint: RankingCheckpoint,
    *,
    evidence: Mapping[str, Any],
    message: str = "",
) -> FanxiuRankingLifecycleCheckpoint:
    """Persist occurrence evidence without changing attempt or Scheduler state."""

    row = session.exec(
        select(FanxiuRankingLifecycleCheckpoint).where(
            FanxiuRankingLifecycleCheckpoint.instance_key == checkpoint.instance_key,
            FanxiuRankingLifecycleCheckpoint.checkpoint_kind == checkpoint.checkpoint_kind,
            FanxiuRankingLifecycleCheckpoint.business_date == checkpoint.business_date,
        )
    ).first()
    if row is None:
        row = FanxiuRankingLifecycleCheckpoint(
            activity_type=checkpoint.activity_type,
            family=checkpoint.family,
            instance_key=checkpoint.instance_key,
            runtime_id=checkpoint.runtime_id,
            activity_id=checkpoint.activity_id,
            checkpoint_kind=checkpoint.checkpoint_kind,
            business_date=checkpoint.business_date,
            due_at=checkpoint.due_at.isoformat(timespec="seconds"),
            status="pending",
        )
    row.evidence = dict(evidence)
    row.message = str(message or row.message or "")
    row.updated_at = time.time()
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def list_ranking_checkpoint_rows(
    session: Session,
    *,
    instance_keys: Iterable[str] | None = None,
) -> list[FanxiuRankingLifecycleCheckpoint]:
    statement = select(FanxiuRankingLifecycleCheckpoint)
    keys = tuple(str(value) for value in (instance_keys or ()) if str(value))
    if keys:
        statement = statement.where(
            FanxiuRankingLifecycleCheckpoint.instance_key.in_(keys)
        )
    return list(session.exec(statement).all())


def quarantine_synthetic_ranking_checkpoint(
    session: Session, *, expected_row: dict, evidence_path: str,
    evidence_sha256: str, reason: str, actor: str,
) -> dict:
    """Archive proven test contamination, never complete or replay a game action.

    The operator must supply a reviewed JSON artifact containing the exact row
    in ``synthetic_checkpoint_rows`` and ``source_test`` under backend/tests.
    Full snapshot comparison, evidence SHA256 and version CAS reject stale or
    ambiguous repairs. Archive insertion and removal are one transaction;
    identical retries return the original audit. Other obligations are untouched.
    """
    import hashlib
    import json
    from pathlib import Path
    from backend.models import FanxiuRankingCheckpointQuarantine as Archive

    proof = Path(evidence_path).read_bytes()
    if hashlib.sha256(proof).hexdigest() != evidence_sha256:
        raise ValueError("Synthetic evidence hash mismatch")
    document = json.loads(proof)
    source = str(document.get("source_test") or "").replace("\\", "/")
    if (not source.startswith("backend/tests/test_") or not source.endswith(".py")
            or expected_row not in document.get("synthetic_checkpoint_rows", [])
            or not reason.strip() or not actor.strip()):
        raise ValueError("Exact synthetic row, test provenance, reason and actor required")
    if (expected_row.get("status") != "error" or expected_row.get("completed_at")
            or not (expected_row.get("result") or {}).get("error_type")):
        raise ValueError("Only proven synthetic technical-error rows can be quarantined")
    Archive.__table__.create(session.get_bind(), checkfirst=True)
    prior = session.get(Archive, expected_row["id"])
    if prior is not None:
        if prior.original != expected_row or prior.provenance.get("sha256") != evidence_sha256:
            raise ValueError("Quarantine identity/evidence conflict")
        return prior.model_dump(mode="json")
    row = session.get(FanxiuRankingLifecycleCheckpoint, expected_row["id"])
    if row is None or row.model_dump(mode="json") != expected_row:
        raise ValueError("Checkpoint snapshot changed; refresh evidence")
    archive = Archive(checkpoint_id=row.id, original=expected_row, provenance={
        "reason": reason, "actor": actor, "source_test": source,
        "evidence_path": str(Path(evidence_path).resolve()), "sha256": evidence_sha256,
    })
    changed = session.exec(delete(FanxiuRankingLifecycleCheckpoint).where(
        FanxiuRankingLifecycleCheckpoint.id == row.id,
        FanxiuRankingLifecycleCheckpoint.updated_at == row.updated_at,
        FanxiuRankingLifecycleCheckpoint.status == "error",
        FanxiuRankingLifecycleCheckpoint.attempt_count == row.attempt_count,
    ).execution_options(synchronize_session=False))
    if changed.rowcount != 1:
        session.rollback()
        raise RuntimeError("Checkpoint changed during quarantine")
    session.add(archive)
    session.commit()
    session.refresh(archive)
    return archive.model_dump(mode="json")


def read_quarantined_ranking_checkpoint(session: Session, checkpoint_id: str) -> dict | None:
    """Read the immutable invalidation audit without consulting game state."""
    from backend.models import FanxiuRankingCheckpointQuarantine as Archive
    row = session.get(Archive, checkpoint_id)
    return row.model_dump(mode="json") if row else None


__all__ = [
    "isolate_expired_magic_invasion_batch",
    "read_ranking_occurrence_isolation",
    "quarantine_synthetic_ranking_checkpoint",
    "read_quarantined_ranking_checkpoint",
    "TERMINAL_CHECKPOINT_STATUSES",
    "clear_terminal_ranking_checkpoint_retries",
    "completed_ranking_checkpoint_keys",
    "ensure_ranking_lifecycle_checkpoint_table",
    "list_ranking_checkpoint_rows",
    "ranking_checkpoint_retry_times",
    "ranking_checkpoint_retry_schedule",
    "reopen_failed_ranking_checkpoint",
    "reopen_incomplete_ranking_checkpoint",
    "ranking_checkpoint_evidence",
    "record_ranking_checkpoint_evidence",
    "record_ranking_checkpoint_result",
]

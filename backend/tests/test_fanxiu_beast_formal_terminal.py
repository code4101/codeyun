"""Durable ranking completion contract, independent of game/UI simulation."""
import pytest

from backend.core.fanxiu.activity.ranking_lifecycle import BEAST_ABYSS_FORMAL_KIND
from backend.core.fanxiu.activity.ranking_lifecycle_store import ranking_checkpoint_result_is_terminal


@pytest.mark.parametrize("kind,status,result,terminal", [
    (BEAST_ABYSS_FORMAL_KIND, "retained", {"achieved": False}, False),
    (BEAST_ABYSS_FORMAL_KIND, "completed", {"achieved": False}, False),
    (BEAST_ABYSS_FORMAL_KIND, "completed", {"achieved": True}, True),
    (BEAST_ABYSS_FORMAL_KIND, "pending", {"achieved": False}, False),
    (BEAST_ABYSS_FORMAL_KIND, "unavailable", {"achieved": False}, True),
    ("daily_reconcile", "retained", {"achieved": False}, True),
])
def test_explicitly_unfinished_formal_target_stays_due(kind, status, result, terminal):
    assert ranking_checkpoint_result_is_terminal(kind, status, result) is terminal


def test_historical_false_completion_does_not_suppress_obligation_or_erase_receipt():
    from sqlmodel import Session, create_engine
    from backend.models import FanxiuRankingLifecycleCheckpoint
    from backend.core.fanxiu.activity.ranking_lifecycle_store import completed_ranking_checkpoint_keys

    engine = create_engine("sqlite://")
    FanxiuRankingLifecycleCheckpoint.__table__.create(engine)
    try:
        with Session(engine) as session:
            row = FanxiuRankingLifecycleCheckpoint(
                activity_type="beast-abyss", family="gameplay_rank", instance_key="current-instance",
                checkpoint_kind=BEAST_ABYSS_FORMAL_KIND, business_date="2026-11-15",
                due_at="2026-11-15T10:05:00+08:00", status="retained",
                result={"achieved": False, "message": "bounded round"},
                evidence={"settled_batch_ids": ["already-consumed"]},
            )
            session.add(row)
            session.commit()
            assert completed_ranking_checkpoint_keys(session, family="gameplay_rank") == set()
            session.refresh(row)
            assert row.evidence == {"settled_batch_ids": ["already-consumed"]}
    finally:
        engine.dispose()

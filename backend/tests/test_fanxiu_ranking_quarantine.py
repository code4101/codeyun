"""Deterministic audit/isolation contract; no game execution."""
import hashlib
import json

import pytest
from sqlmodel import Session, create_engine

from backend.models import FanxiuRankingLifecycleCheckpoint as Checkpoint
from backend.core.fanxiu.activity.ranking_lifecycle_store import (
    list_ranking_checkpoint_rows, quarantine_synthetic_ranking_checkpoint,
    read_quarantined_ranking_checkpoint, ranking_checkpoint_retry_schedule,
)


def test_quarantine_guards_preservation_and_idempotence(tmp_path):
    engine = create_engine("sqlite://")
    Checkpoint.__table__.create(engine)
    with Session(engine) as session:
        def row(key):
            return Checkpoint(instance_key=key, activity_type="beast-abyss",
                family="gameplay_rank", checkpoint_kind="exchange_tail_0030",
                business_date="2026-09-04", due_at="2026-09-04T00:10:00+08:00",
                retry_at="2026-09-04T00:20:00+08:00", status="error",
                result={"error_type": "RuntimeError"}, message="preserve me")
        synthetic, real = row("synthetic"), row("real unfinished")
        session.add_all([synthetic, real])
        session.commit()
        session.refresh(synthetic)
        session.refresh(real)
        original, sibling = synthetic.model_dump(mode="json"), real.model_dump(mode="json")
        path = tmp_path / "proof.json"
        path.write_text(json.dumps({"source_test": "backend/tests/test_fixture.py",
                                   "synthetic_checkpoint_rows": [original]}))
        args = dict(expected_row=original, evidence_path=str(path),
            evidence_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
            reason="reviewed synthetic test contamination", actor="codex:test")
        with pytest.raises(ValueError, match="hash"):
            quarantine_synthetic_ranking_checkpoint(session, **{**args, "evidence_sha256": "bad"})
        # Exact evidence can be valid but stale relative to the live provider.
        synthetic.attempt_count += 1
        session.add(synthetic)
        session.commit()
        with pytest.raises(ValueError, match="snapshot"):
            quarantine_synthetic_ranking_checkpoint(session, **args)
        synthetic.attempt_count -= 1
        session.add(synthetic)
        session.commit()
        audit = quarantine_synthetic_ranking_checkpoint(session, **args)
        assert audit["original"] == original
        assert quarantine_synthetic_ranking_checkpoint(session, **args) == audit
        assert read_quarantined_ranking_checkpoint(session, original["id"]) == audit
        assert [r.model_dump(mode="json") for r in list_ranking_checkpoint_rows(session)] == [sibling]
        assert len(ranking_checkpoint_retry_schedule(session)) == 1

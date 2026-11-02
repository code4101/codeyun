"""Exact occurrence isolation, audit preservation and idempotence; no game model."""
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta

import pytest
from sqlmodel import Session, create_engine

from backend.models import FanxiuRankingLifecycleCheckpoint as Row
from backend.core.fanxiu.activity.ranking_lifecycle import RankingOccurrence
from backend.core.fanxiu.activity.ranking_lifecycle_store import (
    isolate_expired_magic_invasion_batch, read_ranking_occurrence_isolation,
)
from backend.core.fanxiu.data_annotation.tasks.magic_invasion import (
    MagicInvasionOccurrence, _magic_occurrence_checkpoint,
)


def test_expired_unknown_preserves_effect_and_siblings(tmp_path):
    start = datetime.fromisoformat('2026-10-31T10:00:00+08:00')
    end = datetime.fromisoformat('2026-11-01T22:00:00+08:00')
    occurrence = RankingOccurrence('magic-invasion', 'gameplay_rank', '32070002400004',
        32070002, start, end, start, end + timedelta(days=1), 32)
    later = replace(occurrence, runtime_id='later', start_at=start + timedelta(days=7),
                    end_at=end + timedelta(days=7))
    pending = {'batch_id': 'original-batch', 'requested_exorcisms': 124,
               'baseline': {'ranking_score': 491437, 'magic_crystal': 53149}}
    original = {'magic_invasion_reward_batches': {'occurrence_id': occurrence.runtime_id,
        'status': 'collecting', 'measurements': [], 'pending_batch': pending},
        'claims': {'claimed_task_ids': [3007201]}, 'original_error': 'black frame'}
    engine = create_engine('sqlite://')
    Row.__table__.create(engine)
    with Session(engine) as session:
        def row(o):
            return Row(instance_key=o.instance_key, activity_type=o.activity_type, family=o.family,
                runtime_id=o.runtime_id, activity_id=o.activity_id,
                checkpoint_kind='magic_active_1900', business_date='2026-10-31',
                due_at=start.isoformat(), status='error', evidence=deepcopy(original))
        old, sibling = row(occurrence), row(later)
        session.add_all([old, sibling]); session.commit(); session.refresh(old); session.refresh(sibling)
        untouched = sibling.model_dump(mode='json')
        kwargs = dict(occurrence=occurrence, batch_id='original-batch',
                      reason='completion proof lost', evidence_path=str(tmp_path/'proof.json'))
        (tmp_path/'proof.json').write_text('original receipt snapshot')
        with pytest.raises(ValueError):
            isolate_expired_magic_invasion_batch(session, now=end, **kwargs)
        with pytest.raises(RuntimeError):
            isolate_expired_magic_invasion_batch(session, now=end+timedelta(days=1),
                                                 **{**kwargs, 'batch_id': 'wrong-batch'})
        marker = isolate_expired_magic_invasion_batch(session, now=end+timedelta(days=1), **kwargs)
        first = session.get(Row, old.id).model_dump(mode='json')
        assert isolate_expired_magic_invasion_batch(session, now=end+timedelta(days=2), **kwargs) == marker
        assert session.get(Row, old.id).model_dump(mode='json') == first
        assert first['evidence']['magic_invasion_reward_batches']['pending_batch'] == pending
        assert first['evidence']['magic_invasion_reward_batches']['measurements'] == []
        assert first['evidence']['claims'] == original['claims']
        assert first['status'] == 'retained' and first['result']['achieved'] is False
        assert first['result']['outcome'] == 'expired_unknown'
        assert session.get(Row, sibling.id).model_dump(mode='json') == untouched
        assert read_ranking_occurrence_isolation(session, later) is None


def test_magic_evidence_anchor_is_occurrence_start_day():
    occurrence = MagicInvasionOccurrence('32070002400004', 32070002, 32070002400004,
        1793412000000, 1793541600000, 32, 'cross')
    assert _magic_occurrence_checkpoint(occurrence).business_date == '2026-10-31'

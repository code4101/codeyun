"""Persisted quiet-period gate for automatic tasks, independent of scan cadence.

Observation starts when the scanner first sees a source. Every body edit or live
editor lease restarts it; backend restarts preserve the observed fingerprint.
The complete source is checked so typing below an @ also postpones execution.
"""
from .agent_content import digest, source_value

SETTLE_SECONDS = 60


def source_fingerprint(source: dict) -> str:
    return digest([source.get('revision'), source_value([block for block in source['details']
                                if not isinstance(block, dict) or not block.get('aiTaskId')])])


def observe(previous: dict, source: dict, now: float, *, editing=False) -> dict:
    fingerprint = source_fingerprint(source)
    since = previous.get('since', now) if previous.get('fingerprint') == fingerprint else now
    if editing:
        since = now
    return {'fingerprint': fingerprint, 'since': since, 'readyAt': since + SETTLE_SECONDS}


def is_ready(observation: dict, now: float) -> bool:
    return now >= observation['readyAt']

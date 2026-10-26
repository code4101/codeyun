"""Stable OCR evidence from the titleless native reset prompt."""
import json
from pathlib import Path

import pytest

from backend.core.fanxiu.data_annotation.tasks.xianyuan_gift_gui import npc_reset_confirmation_from_tokens


def tokens():
    return json.loads((Path(__file__).parent/'fixtures/fanxiu_npc_reset_confirmation.json').read_text(encoding='utf-8'))


def test_titleless_real_confirmation_has_distinct_controls():
    assert npc_reset_confirmation_from_tokens(tokens()) == {
        'confirm_point': (613.5, 1061.0), 'cancel_point': (306.5, 1061.0)}


def test_a_reset_word_or_missing_control_cannot_authorize_confirmation():
    assert npc_reset_confirmation_from_tokens([t for t in tokens() if t['y'] > 1000]) is None
    assert npc_reset_confirmation_from_tokens([t for t in tokens() if t['text'] != '消']) is None


def test_reversed_controls_fail_closed():
    rows = tokens()
    for row in rows:
        if row['y'] > 1000:
            row['x'] += 307 if row['x'] < 450 else -307
    with pytest.raises(RuntimeError):
        npc_reset_confirmation_from_tokens(rows)

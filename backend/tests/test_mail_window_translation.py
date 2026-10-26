"""Pure same-frame geometry contracts from incident 6187; no simulated game."""
import json
from pathlib import Path

from backend.core.fanxiu.data_annotation.tasks.mail import mail_window_shifted_title_points
from backend.core.fanxiu.runtime_gui.mail import MailWindowGeometry


def sample():
    return json.loads((Path(__file__).parent / 'fixtures/fanxiu_mail_half_row_repeated.json').read_text(encoding='utf8'))


def points(data):
    return mail_window_shifted_title_points(data['mappings'], data['fragments'], MailWindowGeometry(**data['geometry']))


def test_independent_anchors_disambiguate_same_minute_neighbours():
    result = points(sample())
    assert result[2] == (325, 849.5)
    assert result[3] == (325, 1041.5)
    assert 0 not in result  # partly above the annotated safe viewport


def test_repeated_title_and_time_cannot_establish_translation():
    data = sample()
    data['mappings'] = data['mappings'][2:]
    assert points(data) == {}


def test_single_independent_anchor_is_insufficient():
    data = sample()
    data['mappings'] = data['mappings'][1:]
    assert points(data) == {}


def test_disagreeing_anchor_positions_fail_closed():
    data = sample()
    for f in data['fragments']:
        if f['text'] == '道资秘术奖励' or '15：33' in f['text']:
            f['y'] += 40
    assert points(data) == {}


def test_target_requires_its_own_exact_minute():
    data = sample()
    data['mappings'][3]['create_time_text'] = '2026年10月26日13:26'
    assert 3 not in points(data)


def test_target_below_safe_viewport_is_not_clickable():
    data = sample()
    data['geometry']['list_bottom'] = 1100
    assert 3 not in points(data)

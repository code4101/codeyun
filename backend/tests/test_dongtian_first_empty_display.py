"""Native display order, not numeric slot order, owns the master button."""
import json
from pathlib import Path

from backend.core.fanxiu.instrumentation.dongtian_swap import validate_dongtian_empty_master_display


def sample():
    return json.loads((Path(__file__).parent/'fixtures/fanxiu_dongtian_first_empty_display.json').read_text(encoding='utf-8'))


def test_real_two_empty_rows_bind_the_first_native_empty_seat():
    r = sample()
    assert validate_dongtian_empty_master_display(r['snapshot'], {'mine_id':28,'quality':1,'seat_id':1}, r['display'])
    assert not validate_dongtian_empty_master_display(r['snapshot'], {'mine_id':28,'quality':1,'seat_id':2}, r['display'])


def test_reordered_display_does_not_authorize_old_numeric_first():
    r = sample()
    rows = r['display']['rows']
    rows[1], rows[2] = rows[2], rows[1]
    assert not validate_dongtian_empty_master_display(r['snapshot'], {'mine_id':28,'quality':1,'seat_id':1}, r['display'])


def test_incomplete_foreign_or_self_owned_display_cannot_authorize_button():
    for broken in ('process','missing_row','not_materialized','own_master','occupied','union'):
        r = sample()
        if broken == 'process':
            r['display']['evidence']['process_start_ticks'] += 1
        elif broken == 'missing_row':
            r['display']['rows'].pop()
        elif broken == 'not_materialized':
            r['display']['rows'][1]['materialized'] = False
        elif broken == 'own_master':
            r['display']['rows'][0]['guarder_role_id'] = r['snapshot']['own_role_id']
        elif broken == 'occupied':
            r['display']['rows'][1]['occupied'] = True
        else:
            r['snapshot']['mines'][0]['cross_union_id'] += 1
        assert not validate_dongtian_empty_master_display(r['snapshot'], {'mine_id':28,'quality':1,'seat_id':1}, r['display'])

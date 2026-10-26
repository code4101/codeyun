"""Native display order, not numeric slot order, owns the master button."""
import json
from pathlib import Path

from backend.core.fanxiu.instrumentation.dongtian_swap import validate_dongtian_empty_master_display


def sample():
    return json.loads((Path(__file__).parent/'fixtures/fanxiu_dongtian_first_empty_display.json').read_text(encoding='utf-8'))


def coherent_identity_contract():
    # Pure authorization contract, deliberately constructed. The captured real
    # display/model pair is incoherent and must never be a positive fixture.
    r = sample()
    mine = r['snapshot']['mines'][0]
    mine['cross_union_id'] = r['snapshot']['own_union_id']
    for seat in mine['seats']:
        if seat['quality'] == 1:
            seat['empty'] = seat['id'] in (1, 2)
            if seat['empty']:
                seat.update(guarder_present=False, guarder_type=0, guarder_role_id=None, guarder_cross_union_id=None)
    r['display'].update(own_mine=True, team_full=False, has_self_master=False)
    return r


def test_real_incoherent_model_and_display_never_authorizes():
    r = sample()
    assert not validate_dongtian_empty_master_display(r['snapshot'], {'mine_id':28,'quality':1,'seat_id':1}, r['display'])


def test_two_empty_rows_bind_the_first_native_empty_seat():
    r = coherent_identity_contract()
    assert validate_dongtian_empty_master_display(r['snapshot'], {'mine_id':28,'quality':1,'seat_id':1}, r['display'])
    assert not validate_dongtian_empty_master_display(r['snapshot'], {'mine_id':28,'quality':1,'seat_id':2}, r['display'])


def test_reordered_display_does_not_authorize_old_numeric_first():
    r = coherent_identity_contract()
    rows = r['display']['rows']
    rows[1], rows[2] = rows[2], rows[1]
    assert not validate_dongtian_empty_master_display(r['snapshot'], {'mine_id':28,'quality':1,'seat_id':1}, r['display'])


def test_incomplete_foreign_or_self_owned_display_cannot_authorize_button():
    for broken in ('process','missing_row','not_materialized','own_master','occupied','union','native_foreign','native_full','native_recall'):
        r = coherent_identity_contract()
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
        elif broken == 'union':
            r['snapshot']['mines'][0]['cross_union_id'] += 1
        elif broken == 'native_foreign':
            r['display']['own_mine'] = False
        elif broken == 'native_full':
            r['display']['team_full'] = True
        else:
            r['display']['has_self_master'] = True
        assert not validate_dongtian_empty_master_display(r['snapshot'], {'mine_id':28,'quality':1,'seat_id':1}, r['display'])

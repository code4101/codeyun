"""Task-pool resource claims: canonical keys, aliases and read/write overlap rules."""
import pytest

from backend.core.task_pool.resources import (
    canonical_claim, canonical_claims, conflicts, first_conflict, normalize_workspace, workspace_claim,
)


@pytest.fixture
def ws(tmp_path):
    (tmp_path / 'src').mkdir()
    return str(tmp_path)


def key(claim, ws):
    return canonical_claim(claim, ws)['key']


def test_canonical_claim_is_idempotent(ws):
    raws = ['file:src/a.py', {'key': 'dir:src', 'mode': 'read'}, 'feature:  Graph   Planner ',
            'workspace:', 'bogus:thing', 'file:../outside.py', {'key': 'dir:.', 'mode': 'read'}]
    for raw in raws:
        once = canonical_claim(raw, ws)
        assert canonical_claim(once, ws) == once, raw
    assert canonical_claims(canonical_claims(raws, ws), ws) == canonical_claims(raws, ws)


def test_aliases_of_one_file_share_a_key(ws):
    expected = key('file:src/a.py', ws)
    assert expected == f'file:{normalize_workspace(ws)}:src/a.py'
    for alias in ('file:./src//a.py', 'file:src\\a.py', 'file:SRC/A.PY', 'file:src/x/../a.py',
                  f'file:{ws}/src/a.py', f'file:{ws}\\src\\a.py'):
        assert key(alias, ws) == expected, alias
    assert key('dir:src/', ws) == key(f'dir:{ws}/src', ws)
    assert key('feature:Graph  Planner', ws) == key('feature:graph planner', ws)


def test_unknown_or_escaping_claims_fall_back_to_exclusive_workspace(ws, tmp_path_factory):
    other = str(tmp_path_factory.mktemp('other'))
    whole = workspace_claim(ws)
    for raw in ('file:../x.py', f'file:{other}/x.py', 'bogus:x', 'file:', f'workspace:{other}', 42,
                {'key': 'feature:' + normalize_workspace(other) + ':x', 'mode': 'read'}):
        assert canonical_claim(raw, ws) == whole, raw
    assert canonical_claim({'key': 'dir:.', 'mode': 'read'}, ws) == workspace_claim(ws, 'read')
    assert canonical_claim({'key': 'file:a', 'mode': 'admin'}, ws)['mode'] == 'write'


def test_canonical_claims_default_and_write_wins(ws):
    assert canonical_claims([], ws) == [workspace_claim(ws)]
    merged = canonical_claims([{'key': 'file:a', 'mode': 'read'}, {'key': 'file:A', 'mode': 'write'},
                               {'key': 'file:./a', 'mode': 'read'}], ws)
    assert merged == [{'key': key('file:a', ws), 'mode': 'write'}]


@pytest.mark.parametrize('left, right, lmode, rmode, expected', [
    ('file:a.py', 'file:a.py', 'read', 'read', False),
    ('file:a.py', 'file:a.py', 'read', 'write', True),
    ('file:a.py', 'file:b.py', 'write', 'write', False),
    ('dir:src', 'file:src/a.py', 'write', 'read', True),
    ('dir:src', 'file:srcx/a.py', 'write', 'write', False),
    ('dir:src', 'dir:src/sub', 'read', 'write', True),
    ('workspace:', 'feature:x', 'read', 'write', True),
    ('feature:x', 'file:x', 'write', 'write', False),
    ('feature:x', 'feature:X', 'write', 'read', True),
    ('feature:x', 'feature:y', 'write', 'write', False),
])
def test_overlap_rules(ws, left, right, lmode, rmode, expected):
    a = canonical_claim({'key': left, 'mode': lmode}, ws)
    b = canonical_claim({'key': right, 'mode': rmode}, ws)
    assert conflicts(a, b) is expected
    assert conflicts(b, a) is expected


def test_different_workspaces_never_conflict(ws, tmp_path_factory):
    other = str(tmp_path_factory.mktemp('other'))
    assert not conflicts(workspace_claim(ws), workspace_claim(other))
    held = [('t1', canonical_claim({'key': 'file:a', 'mode': 'read'}, ws)),
            ('t2', canonical_claim('dir:src', ws))]
    assert first_conflict([canonical_claim({'key': 'file:a', 'mode': 'read'}, ws)], held) is None
    assert first_conflict([canonical_claim('file:src/z', ws)], held)[0] == 't2'

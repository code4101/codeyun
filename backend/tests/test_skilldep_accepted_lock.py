"""Accepted ("合格") SkillDep packages are locked: every package writer refuses before touching disk."""

import json

import pytest

from backend.core.skilldep_materials import codehub, finalize

MID = 'sd-0123456789ab'


def tree(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob('*')) if p.is_file()}


def write(target, data=b'{"a":1}\n'):
    files = {'data/x.jsonl': data, 'schema.json': b'{}', 'provenance.json': b'{}'}
    return finalize.write_package(target, MID, files, records={'data/x.jsonl': 1}, scope={'kind': 'full'},
                                  status='finalized', source={})


@pytest.fixture
def pkg(tmp_path):
    target = tmp_path / f'名称_{MID}'
    assert write(target)['status'] == 'verified'
    return target


def lock(monkeypatch, ids):
    monkeypatch.setattr(finalize, 'accepted_ids_source', lambda: set(ids))


WRITERS = {
    'write_package': lambda t: write(t.parent / 'new' / t.name),
    'revise_manifest': lambda t: finalize.revise_manifest(t, {'source': {'x': 1}}, reason='t'),
    'rewrite_package': lambda t: finalize.rewrite_package(
        t, {'data/y.jsonl': b'{"b":2}\n', 'schema.json': b'{}', 'provenance.json': b'{}'},
        records={'data/y.jsonl': 1}, scope={}, status='finalized', source={}, reason='t',
        backup_dir=t.parent / 'backup'),
    'strip_package_shells': lambda t: finalize.strip_package_shells(t, reason='t'),
}


@pytest.mark.parametrize('name', WRITERS)
def test_accepted_material_package_is_locked(name, pkg, monkeypatch):
    before = tree(pkg.parent)
    lock(monkeypatch, [MID])
    with pytest.raises(finalize.AcceptedPackageLocked, match='已合格'):
        WRITERS[name](pkg)
    assert tree(pkg.parent) == before and not (pkg.parent / 'new').exists() and not (pkg.parent / 'backup').exists()


@pytest.mark.parametrize('name', WRITERS)
def test_unreachable_codehub_refuses(name, pkg, monkeypatch):
    def broken():
        raise codehub.CodeHubError('GET x 连接失败：ConnectionError')

    monkeypatch.setattr(finalize, 'accepted_ids_source', finalize.fetch_accepted_ids)
    monkeypatch.setattr(codehub.CodeHubSkillDep, '__init__', lambda self, *a, **k: None)
    monkeypatch.setattr(codehub.CodeHubSkillDep, 'accepted', lambda self: broken())
    before = tree(pkg.parent)
    with pytest.raises(finalize.AcceptedPackageLocked, match='无法从 CodeHub 读取合格素材列表'):
        WRITERS[name](pkg)
    assert tree(pkg.parent) == before


def test_other_accepted_ids_do_not_block(pkg, monkeypatch):
    lock(monkeypatch, ['sd-ffffffffffff'])
    assert finalize.revise_manifest(pkg, {'source': {'x': 1}}, reason='t')['status'] == 'revised'


def test_id_from_dir_suffix_or_manifest(tmp_path, pkg, monkeypatch):
    assert finalize.package_material_ids(pkg) == {MID}
    renamed = pkg.rename(tmp_path / 'noid')  # dir lost its suffix: manifest still identifies it
    lock(monkeypatch, [MID])
    with pytest.raises(finalize.AcceptedPackageLocked):
        finalize.revise_manifest(renamed, {'source': {}}, reason='t')
    with pytest.raises(finalize.AcceptedPackageLocked, match='无法确定'):
        finalize.ensure_not_accepted(tmp_path / 'missing')


def test_codehub_accepted_reads_plan_endpoint(monkeypatch):
    seen = {}

    class Response:
        ok, status_code = True, 200

        def json(self):
            return [MID, 'sd-111111111111']

    def request(method, url, **kwargs):
        seen.update(method=method, url=url, auth=kwargs['headers']['Authorization'])
        return Response()

    client = object.__new__(codehub.CodeHubSkillDep)
    client._peer, client.api_base, client.backoff = {'token': 'tok'}, 'https://hub/api', 0
    monkeypatch.setattr(codehub.requests, 'request', request)
    assert client.accepted() == [MID, 'sd-111111111111']
    assert seen == {'method': 'GET', 'url': 'https://hub/api/data-platform/skill-dependency/plan/accepted',
                    'auth': 'Bearer tok'}
    Response.json = lambda self: {'items': [1]}
    with pytest.raises(codehub.CodeHubError, match='格式'):
        client.accepted()


def test_restore_native_script_refuses_accepted(tmp_path, pkg, monkeypatch):
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        'skilldep_restore_native', Path(__file__).resolve().parents[2] / "scripts" / "resources/skilldep_restore_native.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    lock(monkeypatch, [MID])
    before = tree(pkg.parent)
    mapping = {'material_id': MID, 'target': str(pkg), 'expected_manifest_sha256': 'x', 'files': []}
    with pytest.raises(finalize.AcceptedPackageLocked):
        mod.restore(mapping, tmp_path / 'r' / 'receipt.json')
    assert tree(pkg.parent) == before and not (tmp_path / 'r').exists()
    assert json.loads((pkg / 'manifest.json').read_bytes())['material_id'] == MID


def test_codehub_withdraw_accepted_puts_false(monkeypatch):
    seen = {}

    class Response:
        ok, status_code = True, 200

        def json(self):
            return {'id': MID, 'stage': 'accept'}

    def request(method, url, **kwargs):
        seen.update(method=method, url=url, json=kwargs['json'])
        return Response()

    client = object.__new__(codehub.CodeHubSkillDep)
    client._peer, client.api_base, client.backoff = {'token': 'tok'}, 'https://hub/api', 0
    monkeypatch.setattr(codehub.requests, 'request', request)
    assert client.withdraw_accepted(MID)['stage'] == 'accept'
    assert seen == {'method': 'PUT', 'json': {'accepted': False},
                    'url': f'https://hub/api/data-platform/skill-dependency/plan/materials/{MID}/accepted'}

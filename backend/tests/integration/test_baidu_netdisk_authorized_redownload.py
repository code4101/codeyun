from types import SimpleNamespace

import pytest

from backend.core.baidu_netdisk.client import NetdiskClient, StepFailed
from backend.core.baidu_netdisk.ledger import TransferLedger
from backend.core.baidu_netdisk.asset_client import AssetNetdiskClient


def test_selection_count_reads_marker_merged_into_header():
    from backend.core.baidu_netdisk.client import Screen, selection_count
    def line(text, x):
        return {'text':text,'x':x,'y':274,'w':150,'h':18}
    screen = Screen({'width':1213,'height':864},
                    [line('文件已选中1个文件/文件夹',139),line('大小',805),line('修改时间',1095)])
    assert selection_count(screen) == 1
    screen.lines[0]['text'] = '文件已全部加载，共2个'
    assert selection_count(screen) is None


def test_similar_folder_candidate_and_conflicting_material_id(monkeypatch):
    from backend.core.baidu_netdisk.client import similar_folder_row
    rows = [{'name':'其它设计领域','kind':'dir','line':{'x':1}},
            {'name':'品牌视觉设计','kind':'dir','line':{'x':2}}]
    monkeypatch.setattr('backend.core.baidu_netdisk.client.list_rows', lambda _: rows)
    assert similar_folder_row(None, '其他设计领域') == {'x':1}
    rows[:] = [{'name':'服装纸样_sd-d7e328ed3b9b','kind':'dir','line':{'x':1}}]
    assert similar_folder_row(None, '服装纸样_sd-d7e328ed3b9a') is None
    rows.append({'name':'服装_sd-d7e328ed3b9a','kind':'dir','line':{'x':2}})
    assert similar_folder_row(None, '服装纸样_sd-d7e328ed3b9a') == {'x':2}
    rows[:] = [{'name':'公司行政常用管理制度大全_sd-f33dc5fb6f...','kind':'dir','line':{'x':3}}]
    assert similar_folder_row(None, '公司行政常用管理制度大全_sd-f33dc5fb6f11') == {'x':3}
    assert similar_folder_row(None, '公司行政常用管理制度大全_sd-f33dc5fb7f11') is None


def test_redownload_claim_is_durable_and_keeps_original_history(tmp_path):
    ledger = TransferLedger(tmp_path / 'ledger.json')
    original, _ = ledger.begin('download_dir', remote_path='/a', local_dir=str(tmp_path))
    key = original['key']
    ledger.update(key, 'submitted', resource_id='123')
    assert ledger.claim_folder_redownload(key, 'explicit-user-retry')
    reopened = TransferLedger(ledger.path)
    assert not reopened.claim_folder_redownload(key, 'explicit-user-retry')
    result = reopened.get(key)
    assert result['state'] == 'submitted'
    assert result['facts']['resource_id'] == '123'
    assert [h['state'] for h in result['history']][:2] == ['planned', 'submitted']
    ledger.update(key, 'verified')
    with pytest.raises(ValueError, match='unfinished'):
        ledger.claim_folder_redownload(key, 'another-user-retry')


def test_redownload_navigation_failure_does_not_rewrite_historical_submission(tmp_path, monkeypatch):
    ledger = TransferLedger(tmp_path / 'ledger.json')
    local = str((tmp_path / 'raw').resolve())
    original, _ = ledger.begin('download_dir', remote_path='/a', local_dir=local)
    ledger.update(original['key'], 'submitted', resource_id='123')
    client = NetdiskClient(ledger=ledger, lease_check=lambda: None)
    def refuse(*args):
        raise StepFailed('root_not_verified')
    client.open_remote_dir = refuse
    monkeypatch.setattr('backend.core.baidu_netdisk.client.snapshot_dir', lambda *a, **kw: pytest.fail('queue-only repeat must not scan local files'))
    monkeypatch.setattr('backend.core.baidu_netdisk.client.write_manifest', lambda *a, **kw: pytest.fail('queue-only repeat must preserve the original manifest'))
    result = client.download_dir('/a', local, client_download_dir=tmp_path,
                                 defer_inventory=True, redownload_authorization='user-retry', submit_only=True)
    assert result.status == 'needs_review'
    assert ledger.get(original['key'])['state'] == 'submitted'
    assert 'before_submit' not in ledger.get(original['key'])['facts']
    assert client.download_dir('/a', local, client_download_dir=tmp_path,
                               defer_inventory=True, redownload_authorization='user-retry', submit_only=True).status == 'already_resubmitted'


def test_profile_restore_requires_exact_version_and_dpi_before_resize():
    client = object.__new__(AssetNetdiskClient)
    client._specs = lambda: [{'role':'main', 'facts':{'width':1213,'height':864,'client_version':'8','dpi':96}}]
    client.client_windows = lambda: [{'id':'one', 'title':'百度网盘'}]
    client._window_facts = lambda _: {'width':1138,'height':864,'client_version':'wrong','dpi':96}
    client.account = SimpleNamespace(pace=lambda: pytest.fail('identity must be proven first'))
    with pytest.raises(StepFailed) as error:
        client.restore_profile_size()
    assert error.value.code == 'profile_restore_identity_mismatch'


def test_profile_restore_rechecks_full_role_after_one_resize():
    client = object.__new__(AssetNetdiskClient)
    client._specs = lambda: [{'role':'main', 'facts':{'width':1213,'height':864,'client_version':'8','dpi':96}}]
    client.client_windows = lambda: [{'id':'one', 'title':'百度网盘'}]
    client._window_facts = lambda _: {'width':1138,'height':864,'client_version':'8','dpi':96}
    events = []
    client._refuse_interference = lambda *a: events.append('interference')
    client.account = SimpleNamespace(pace=lambda: events.append('pace'), record_activity=lambda:events.append('record'))
    client.driver = SimpleNamespace(inner=SimpleNamespace(restore_client_size=lambda *a:events.append(a) or {}))
    client.main_window = lambda: events.append('full-profile') or 'one'
    assert client.restore_profile_size()['status'] == 'restored'
    assert events == ['interference','pace',('one',1213,864),'record','full-profile']

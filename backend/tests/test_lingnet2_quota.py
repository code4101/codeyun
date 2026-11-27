import json
from pathlib import Path

import httpx

from backend.core.ai.providers import quota
from backend.core.runtime.lingnet2_quota import shared_codex_quota
from backend.core.runtime.lingnet2_supplier_feed import shared_legacy_suppliers


def _account(home: Path, account_id: str) -> None:
    home.mkdir(exist_ok=True)
    (home / "auth.json").write_text(json.dumps({
        "auth_mode": "chatgpt", "tokens": {"account_id": account_id},
    }), encoding="utf-8")


def test_lingnet2_reads_the_existing_snapshot_only_for_the_matching_account(tmp_path, monkeypatch):
    old, new = tmp_path / "old", tmp_path / "new"
    _account(old, "same-account")
    _account(new, "same-account")
    snapshot = {"resource": "account:codex", "data": {"general_window": {"points": ["existing history"]}}}
    monkeypatch.setattr(quota, "resource_quota", lambda resource, _: snapshot if resource == "account:codex" else None)

    with shared_codex_quota({"LINGNET2_CODEX_HOME": str(new)}, old) as feed, httpx.Client(trust_env=False) as client:
        url = feed["LINGNET2_QUOTA_URL"]
        account = url.format(resource="account%3Acodex")
        credentials = {"Authorization": "Bearer " + feed["LINGNET2_QUOTA_TOKEN"]}
        assert client.get(account).status_code == 403
        assert client.get(url.format(resource="other"), headers=credentials).status_code == 404
        assert client.get(account, headers=credentials).json() == snapshot
        _account(new, "different-account")
        assert client.get(account, headers=credentials).status_code == 410

    with shared_codex_quota({"LINGNET2_CODEX_HOME": str(new)}, old) as feed:
        assert feed == {}


def test_custom_provider_never_borrows_the_chatgpt_snapshot(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    _account(old, "same-account")
    _account(new, "same-account")
    (new / "config.toml").write_text('model_provider = "custom"\n', encoding="utf-8")
    with shared_codex_quota({"LINGNET2_CODEX_HOME": str(new)}, old) as feed:
        assert feed == {}


def test_managed_quota_rechecks_account_even_when_the_provider_id_is_unchanged(tmp_path, monkeypatch):
    old, new = tmp_path / '.codex', tmp_path / 'runner'
    _account(old, 'same-account')
    _account(new, 'same-account')
    monkeypatch.setattr(Path, 'home', classmethod(lambda _: tmp_path))
    settings = {'LINGNET2_CODEX_HOME': str(new), 'LINGNET2_CODEX_LEGACY_RESOURCE': 'account:codex',
                'LINGNET2_CODEX_MODEL': 'gpt-5.5', 'LINGNET2_MANAGED_SUPPLIERS': '1',
                'LINGNET2_MANAGED_SUPPLIER_HOME': str(tmp_path / 'suppliers')}
    snapshot = {'resource': 'account:codex', 'data': {'balance': 3}}
    with shared_legacy_suppliers(settings, lambda *_: None, lambda *_: None, lambda _: snapshot) as feed:
        url = feed['LINGNET2_QUOTA_URL'].format(resource='account%3Acodex')
        headers = {'Authorization': 'Bearer ' + feed['LINGNET2_QUOTA_TOKEN']}
        with httpx.Client(trust_env=False) as client:
            assert client.get(url, headers=headers).json() == snapshot
            _account(new, 'changed-account')
            assert client.get(url, headers=headers).status_code == 410

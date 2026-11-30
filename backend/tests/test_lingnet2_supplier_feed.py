import json
from urllib.parse import urljoin

import httpx
import pytest

from backend.core.runtime.lingnet2_supplier_feed import shared_legacy_suppliers
from backend.core.runtime.lingnet2_supplier_profiles import legacy_supplier_id


def test_legacy_supplier_feed_reads_the_current_resource_and_limits_its_scope():
    settings = {
        'LINGNET2_CODEX_MODEL': 'gpt-5.5',
        'LINGNET2_CODEX_LEGACY_RESOURCE': 'account:codex',
        'LINGNET2_CODEX_SUPPLIER_TEST_MODELS': 'gpt-5.5,gpt-5.6',
        'LINGNET2_CODEX_SUPPLIER_TEST_LEGACY_RESOURCE': 'api-test',
    }
    keys = iter(['test-key-first', 'test-key-second'])
    calls = []

    def resolve(harness, model, resource):
        calls.append((harness, model, resource))
        if resource == 'account:codex':
            return {'resource': resource, 'provider': 'openai', 'account': True, 'model': model}
        return {'resource': resource, 'provider': 'openai', 'account': False, 'model': 'gpt-5.5-wire',
                'protocol': 'openai', 'base_url': 'http://127.0.0.1:8080/v1', 'key': next(keys)}

    with shared_legacy_suppliers(settings, resolve) as feed, httpx.Client(trust_env=False) as client:
        url = feed['LINGNET2_LEGACY_SUPPLIER_URL']
        headers = {'Authorization': f"Bearer {feed['LINGNET2_LEGACY_SUPPLIER_TOKEN']}"}
        query = {'harness': 'codex', 'resource': 'api-test', 'model': 'gpt-5.5'}
        assert client.get(url, params=query).status_code == 403
        assert client.get(url, params={**query, 'harness': 'dsh'}, headers=headers).status_code == 403
        assert client.get(url, params={**query, 'model': 'other'}, headers=headers).status_code == 403
        assert client.get(url, params=[*query.items(), ('model', 'gpt-5.6')], headers=headers).status_code == 400
        assert calls == []

        first = client.get(url, params=query, headers=headers)
        second = client.get(url, params=query, headers=headers)
        assert first.status_code == second.status_code == 200
        assert first.headers['Cache-Control'] == 'no-store'
        assert first.json()['wireModel'] == 'gpt-5.5-wire'
        assert first.json()['key'] == 'test-key-first'
        assert second.json()['key'] == 'test-key-second'
        assert first.json()['codexProviderId'] == second.json()['codexProviderId']

        account = client.get(url, params={**query, 'resource': 'account:codex'}, headers=headers)
        assert account.status_code == 200
        assert account.json()['account'] is True
        assert 'key' not in account.json()


def test_managed_policy_reads_current_order_with_original_resource_ids():
    settings = {'LINGNET2_MANAGED_SUPPLIERS': '1', 'LINGNET2_CODEX_MODEL': 'gpt-5.5',
                'LINGNET2_CODEX_LEGACY_RESOURCE': 'first'}
    order = ['first', 'second']
    routes = {'gpt-5.5': order, 'gpt-new': ['first', 'second']}

    def policies(harnesses):
        assert harnesses == {'codex'}
        return {'codex': {'model': 'gpt-5.5', 'routes': routes}}

    def resolve(_harness, model, resource):
        return {'resource': resource, 'provider': 'openai', 'account': False, 'model': model,
                'protocol': 'openai', 'base_url': 'http://127.0.0.1:8080/v1', 'key': 'test-key'}

    with shared_legacy_suppliers(settings, resolve, policies) as feed, httpx.Client(trust_env=False) as client:
        supplier = feed['LINGNET2_LEGACY_SUPPLIER_URL']
        url = urljoin(supplier, 'policies')
        headers = {'Authorization': 'Bearer ' + feed['LINGNET2_LEGACY_SUPPLIER_TOKEN']}
        assert client.get(url).status_code == 403
        query = {'harness': 'codex', 'model': 'gpt-new', 'resource': 'first'}
        assert client.get(supplier, params=query, headers=headers).status_code == 403
        response = client.get(url, headers=headers)
        assert response.headers['Cache-Control'] == 'no-store'
        assert response.json()['codex']['routes']['gpt-5.5'] == ['first', 'second']
        assert client.get(supplier, params=query, headers=headers).status_code == 200
        assert client.get(supplier, params={**query, 'resource': 'second'}, headers=headers).status_code == 403
        order.reverse()
        routes.pop('gpt-new')
        assert client.get(url, headers=headers).json()['codex']['routes']['gpt-5.5'] == ['second', 'first']
        assert client.get(supplier, params=query, headers=headers).status_code == 403


def test_managed_new_provider_allows_enrolled_history_after_removing_it_from_the_matrix(tmp_path):
    root = tmp_path / 'supplier-home'
    settings = {'LINGNET2_MANAGED_SUPPLIERS': '1', 'LINGNET2_MANAGED_SUPPLIER_HOME': str(root),
                'LINGNET2_CODEX_MODEL': 'gpt-5.5', 'LINGNET2_CODEX_LEGACY_RESOURCE': 'existing'}
    routes = {'gpt-5.5': ['existing']}
    directory = {'added': {'label': '新供应', 'models': ['gpt-5.5']}}

    def policies(harnesses, *, include_suppliers):
        assert harnesses == {'codex'} and include_suppliers
        return {'policies': {'codex': {'model': 'gpt-5.5', 'routes': routes}}, 'suppliers': {'codex': directory}}

    def resolve(_harness, model, resource):
        return {'resource': resource, 'provider': 'openai', 'account': False, 'model': model,
                'protocol': 'openai', 'base_url': 'http://127.0.0.1:8080/v1', 'key': 'test-added-key'}

    def quota(resource):
        return {'resource': resource, 'provider': 'openai', 'data': {'balance': 3}}

    for restarting in (False, True):
        with shared_legacy_suppliers(settings, resolve, policies, quota) as feed, httpx.Client(trust_env=False) as client:
            url = feed['LINGNET2_LEGACY_SUPPLIER_URL']
            headers = {'Authorization': 'Bearer ' + feed['LINGNET2_LEGACY_SUPPLIER_TOKEN']}
            query = {'harness': 'codex', 'model': 'gpt-5.5', 'resource': 'added'}
            quota_url = feed['LINGNET2_QUOTA_URL'].replace('{resource}', 'added')
            assert client.get(quota_url).status_code == 403
            assert client.get(urljoin(url, 'policies'), headers=headers).status_code == 200
            assert client.get(url, headers=headers, params=query).status_code == (200 if restarting else 403)
            assert client.get(quota_url, headers=headers).status_code == (200 if restarting else 410)
            if not restarting:
                routes['gpt-5.5'] = ['added', 'existing']
                assert client.get(urljoin(url, 'policies'), headers=headers).status_code == 200
                assert client.get(url, headers=headers, params=query).json()['key'] == 'test-added-key'
                assert client.get(quota_url, headers=headers).json() == quota('added')
                (root / 'codex' / legacy_supplier_id('added')).mkdir(parents=True)
                routes['gpt-5.5'] = ['existing']
            else:
                directory.clear()
                assert client.get(urljoin(url, 'policies'), headers=headers).status_code == 200
                assert client.get(url, headers=headers, params=query).status_code == 403
                assert client.get(quota_url, headers=headers).status_code == 410


def test_agent_settings_feed_preserves_only_skill_and_memory_switches(tmp_path):
    codex = tmp_path / '.codex'
    codex.mkdir()
    disabled = codex / 'skills' / 'test' / 'SKILL.md'
    (codex / 'config.toml').write_text('[features]\nmemories = true\n'
        '[memories]\ngenerate_memories = false\n[[skills.config]]\n'
        f'path = {json.dumps(str(disabled))}\nenabled = false\n[env]\nDEMO_KEY = "discarded-Codex-secret"\n', encoding='utf-8')
    claude = tmp_path / '.claude'
    claude.mkdir()
    (claude / 'settings.json').write_text(json.dumps({'autoMemoryEnabled': False, 'skillOverrides': {'test': 'off'},
                                                    'env': {'DEMO_KEY': 'discarded-Claude-secret'}}), encoding='utf-8')
    settings = {'LINGNET2_CODEX_MODEL': 'gpt-5.5', 'LINGNET2_CODEX_LEGACY_RESOURCE': 'original',
                'LINGNET2_SHARED_AGENT_HOME': str(tmp_path)}
    with shared_legacy_suppliers(settings, lambda *_: None) as feed, httpx.Client(trust_env=False) as client:
        url = urljoin(feed['LINGNET2_LEGACY_SUPPLIER_URL'], '/agent-settings/')
        headers = {'Authorization': 'Bearer ' + feed['LINGNET2_LEGACY_SUPPLIER_TOKEN']}
        assert client.get(url + 'codex').status_code == 403
        config = client.get(url + 'codex', headers=headers).raise_for_status().json()
        assert config['memory'] == {'features.memories': True, 'memories.use_memories': True, 'memories.generate_memories': False}
        assert len(config['disabledSkills']) == 1 and set(config) == {'memory', 'disabledSkills'}
        assert client.get(url + 'claude', headers=headers).raise_for_status().json() == {
            'memory': {'autoMemoryEnabled': False}, 'skillOverrides': {'test': 'off'},
        }


def test_claude_mcp_reuses_the_original_node_with_a_fresh_trace(tmp_path, monkeypatch):
    from lingnet import ServiceHost
    from backend.plugins.modules import lingnet as codeyun_lingnet

    data = tmp_path / 'legacy'
    monkeypatch.setattr(codeyun_lingnet, 'CodeYunHost', lambda: ServiceHost(data))
    settings = {'LINGNET2_SHARED_AGENT_HOME': str(tmp_path), 'LINGNET2_HOST_TOOL_APPROVALS': '1',
                'LINGNET2_CLAUDE_APPROVALS': '1'}
    with shared_legacy_suppliers(settings) as feed, httpx.Client(trust_env=False) as client:
        url = urljoin(feed['LINGNET2_LEGACY_SUPPLIER_URL'], '/claude-mcp')
        assert client.get(url).status_code == 403
        client.headers['Authorization'] = 'Bearer ' + feed['LINGNET2_LEGACY_SUPPLIER_TOKEN']
        first = client.get(url).raise_for_status().json()['lingnet']
        second = client.get(url).raise_for_status().json()['lingnet']
        assert first['args'] == ['-m', 'lingnet.mcp', '--data-dir', str(data)]
        assert first['env']['LINGNET_TRACE'] != second['env']['LINGNET_TRACE']


def test_original_native_execution_rechecks_owner_role_before_dispatch(tmp_path, monkeypatch):
    from lingnet import ServiceHost
    from backend.plugins.modules import lingnet as codeyun_lingnet

    host = ServiceHost(tmp_path / 'legacy')
    users = [{'id': '7', 'superuser': True}, {'id': '9', 'superuser': True}]
    monkeypatch.setattr(host, 'list_users', lambda: users)
    monkeypatch.setattr(codeyun_lingnet, 'CodeYunHost', lambda: host)
    settings = {'LINGNET2_SHARED_AGENT_HOME': str(tmp_path), 'LINGNET2_LEGACY_WEB_OWNER': '7'}
    with shared_legacy_suppliers(settings) as feed, httpx.Client(trust_env=False) as client:
        url = urljoin(feed['LINGNET2_LEGACY_SUPPLIER_URL'], '/native-owner')
        assert client.get(url).status_code == 403
        client.headers['Authorization'] = 'Bearer ' + feed['LINGNET2_LEGACY_SUPPLIER_TOKEN']
        assert client.get(url).raise_for_status().json() == {'id': '7'}
        users[0]['superuser'] = False
        assert client.get(url).status_code == 403


def test_message_price_feed_uses_the_original_turn_pricing(tmp_path, monkeypatch):
    from lingnet.chat import pricing_catalog
    from lingnet.chat.pricing import estimate_token_cost

    def catalog_lookup(_model, *, request=False):
        assert not request
        return None

    monkeypatch.setattr(pricing_catalog, 'model_price', catalog_lookup)
    settings = {'LINGNET2_SHARED_AGENT_HOME': str(tmp_path)}
    tokens = {'input': 280, 'output': 30, 'cached_input': 0,
              'cache_write_input': 50, 'cache_write_long_input': 20, 'scope': 'main-loop'}
    models = ['claude-sonnet-5-5', 'gpt-6.2-sol', 'fixture-unpriced']
    rows = [{'model': model, 'tokens': tokens} for model in models]
    with shared_legacy_suppliers(settings) as feed, httpx.Client(trust_env=False) as client:
        url = urljoin(feed['LINGNET2_LEGACY_SUPPLIER_URL'], '/message-prices')
        assert client.post(url, json=rows).status_code == 403
        client.headers['Authorization'] = 'Bearer ' + feed['LINGNET2_LEGACY_SUPPLIER_TOKEN']
        prices = client.post(url, json=rows).raise_for_status().json()
        assert prices == [estimate_token_cost(model, tokens, research=False) for model in models]
        assert prices[2] is None
        rows[0]['tokens'] = {**tokens, 'input': -1}
        assert client.post(url, json=rows).status_code == 400


def test_message_price_feed_prices_deepseek_by_message_time(tmp_path, monkeypatch):
    from backend.core.ai.providers import deepseek_pricing

    seen = {}

    class Phase:
        def __init__(self, phase):
            self.phase = phase

    def phase(moment):
        seen['moment'] = moment
        return Phase('peak')

    monkeypatch.setattr(deepseek_pricing, 'deepseek_phase', phase)
    row = {'model': 'deepseek-v4.1-flash', 'at': 1796003097062,
           'tokens': {'input': 1_000_000, 'output': 100_000, 'cached_input': 200_000, 'scope': 'main-loop'}}
    with shared_legacy_suppliers({'LINGNET2_SHARED_AGENT_HOME': str(tmp_path)}) as feed, \
            httpx.Client(trust_env=False) as client:
        client.headers['Authorization'] = 'Bearer ' + feed['LINGNET2_LEGACY_SUPPLIER_TOKEN']
        url = urljoin(feed['LINGNET2_LEGACY_SUPPLIER_URL'], '/message-prices')
        price = client.post(url, json=[row]).raise_for_status().json()[0]
        assert price['usd'] == pytest.approx(0.3612)  # .24 未命中 + .0012 命中 + .12 输出
        assert (seen['moment'].hour, seen['moment'].minute) == (9, 44)
        assert any('忙时' in item for item in price['assumptions'])
        row['at'] = -1
        assert client.post(url, json=[row]).status_code == 400

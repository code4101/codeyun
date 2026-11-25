from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
from queue import Queue
import shutil
from subprocess import PIPE
from threading import Thread
import time

import pytest
import requests
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.core.reference_data.exchange_rates import ExchangeRateStore, ExchangeRateUnavailable, WEEK, RETRY


def rows(rate=6.6665, day='2026-11-16'):
    return [{'base': 'USD', 'quote': key, 'rate': value, 'date': day} for key, value in [('CNY', rate), ('EUR', .86)]]


def test_weekly_cache_and_same_day_cross_rates(tmp_path):
    now, calls = [1_000_000_000], []
    store = ExchangeRateStore(tmp_path / 'rates.json', fetch=lambda: calls.append(1) or rows(), clock=lambda: now[0])
    store.refresh()
    assert store.snapshot()['rates']['CNY'] == 6.6665
    assert store.snapshot('CNY')['rates']['USD'] == pytest.approx(1 / 6.6665)
    assert store.snapshot('EUR')['rates']['CNY'] == pytest.approx(6.6665 / .86)
    now[0] += WEEK - 1
    assert not store.due()
    assert store.refresh()['status'] == 'cached'
    assert len(calls) == 1  # 常规读取和一周内复查不访问外部源
    now[0] += 2
    assert store.snapshot()['stale'] is True
    store.refresh()
    assert len(calls) == 2 and not store.snapshot()['stale']


def test_failed_refresh_preserves_good_snapshot_and_retries_next_day(tmp_path):
    now = [1_000_000_000]
    store = ExchangeRateStore(tmp_path / 'rates.json', fetch=rows, clock=lambda: now[0])
    store.refresh()
    before = store.snapshot()
    now[0] += WEEK + 1
    store.fetch = lambda: (_ for _ in ()).throw(RuntimeError('offline'))
    with pytest.raises(ExchangeRateUnavailable):
        store.refresh()
    after = store.snapshot()
    assert after['rates'] == before['rates'] and after['updated_at'] == before['updated_at']
    assert after['stale'] and not store.due()
    now[0] += RETRY + 1
    assert store.due()


def test_first_failure_is_also_backed_off(tmp_path):
    store = ExchangeRateStore(tmp_path / 'rates.json', fetch=lambda: [], clock=lambda: 1_000_000_000)
    with pytest.raises(ExchangeRateUnavailable):
        store.refresh()
    assert not store.due()
    with pytest.raises(ExchangeRateUnavailable):
        store.snapshot()


@pytest.mark.parametrize('bad', [rows(float('nan')), rows(-1), rows(6.7, '2026-11-15'), [rows()[0], rows(day='2026-11-14')[1]]])
def test_invalid_or_older_data_never_replaces_good_rates(tmp_path, bad):
    store = ExchangeRateStore(tmp_path / 'rates.json', fetch=rows)
    store.refresh()
    store.fetch = lambda: bad
    with pytest.raises(ExchangeRateUnavailable):
        store.refresh(force=True)
    assert store.snapshot()['rates']['CNY'] == 6.6665
    assert store.snapshot()['rate_date'] == '2026-11-16'


def test_concurrent_refresh_fetches_once(tmp_path):
    calls = []
    def fetch():
        calls.append(1)
        time.sleep(.08)
        return rows()
    store = ExchangeRateStore(tmp_path / 'rates.json', fetch=fetch)
    with ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(lambda _: store.refresh(), range(5)))
    assert len(calls) == 1


def test_http_base_conversion_and_initial_background_fill(tmp_path, monkeypatch):
    from backend.api.routes.reference_data import exchange_rates as api
    store = ExchangeRateStore(tmp_path / 'rates.json', fetch=rows)
    monkeypatch.setattr(api, 'exchange_rate_store', lambda: store)
    monkeypatch.setattr(api, 'get_exchange_rates', store.snapshot)
    monkeypatch.setattr(api, 'refresh_exchange_rates_if_due', store.refresh)
    app = FastAPI()
    app.include_router(api.router, prefix='/api/exchange-rates')
    with TestClient(app) as client:
        assert client.get('/api/exchange-rates').status_code == 503
        response = client.get('/api/exchange-rates?base=CNY')
        assert response.status_code == 200
        assert response.json()['rates']['USD'] == pytest.approx(1 / 6.6665)
        assert client.get('/api/exchange-rates?base=ZZZ').status_code == 404
        assert client.get('/api/exchange-rates?base=BADINPUT').status_code == 422


@pytest.mark.parametrize(('rate', 'expected'), [(1 / 8192, 0.000122070312), (3 / 8192, 0.000366210938)])
def test_rates_round_exact_decimal_midpoints_to_even(tmp_path, rate, expected):
    # Pin the wire value across runtimes: JavaScript toFixed rounds these ties up.
    store = ExchangeRateStore(tmp_path / 'rates.json', fetch=lambda: rows(rate))
    store.refresh()
    assert store.snapshot()['rates']['CNY'] == expected


def test_node_projection_through_existing_http_route(tmp_path, monkeypatch):
    from psutil import Process
    from backend.api.routes.reference_data import exchange_rates as api
    from backend.core.runtime import exchange_rate_projection as runtime
    from backend.core.services.launcher import run_quiet

    node = shutil.which('node')
    if node is None:
        pytest.skip('candidate requires Node.js 22.18 or later')
    version = run_quiet([node, '--version'], capture_output=True, text=True, check=True).stdout.strip()
    if tuple(map(int, version.removeprefix('v').split('.')[:2])) < (22, 18):
        pytest.skip('candidate requires Node.js 22.18 or later')

    now = [1_000_000_000]
    quotes = rows(1 / 8192) + [{'base': 'USD', 'quote': 'GBP', 'rate': 3 / 8192, 'date': '2026-11-16'}]
    store = ExchangeRateStore(tmp_path / 'node.json', fetch=lambda: quotes, clock=lambda: now[0])
    monkeypatch.setattr(api, 'exchange_rate_store', lambda: store)
    monkeypatch.setattr(api, 'refresh_exchange_rates_if_due', store.refresh)
    monkeypatch.setattr(api, 'get_exchange_rates', lambda base: pytest.fail(f'Node projection did not serve {base}'))
    app = FastAPI()
    app.include_router(api.router, prefix='/api/exchange-rates')

    original = Path(__file__).parents[1] / 'services/reference_data/exchange_rates.mts'
    source = tmp_path / original.name
    source.write_bytes(original.read_bytes())
    service = runtime.ExchangeRateProjectionService(source)
    monkeypatch.setattr(runtime, '_managed', service)
    monkeypatch.delenv(runtime.PORT_SETTING, raising=False)
    monkeypatch.delenv('CODEYUN_EXCHANGE_RATES_NODE_ENABLED', raising=False)
    header = 'X-CodeYun-Exchange-Rates-Projection'

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            initial = list(pool.map(lambda _: runtime.ensure_exchange_rate_projection(), range(2)))
        assert {status['status'] for status in initial} == {'started', 'running'}, initial
        assert initial[0]['pid'] == initial[1]['pid']
        first_port = service.port
        with TestClient(app) as client:
            assert client.get('/api/exchange-rates').status_code == 503
            for base in ('usd', 'CNY', 'EUR', 'GBP'):
                response = client.get('/api/exchange-rates', params={'base': base})
                assert response.status_code == 200
                assert response.headers[header] == 'typescript'
                assert response.json() == store.snapshot(base)
            unsupported = client.get('/api/exchange-rates?base=ZZZ')
            assert unsupported.status_code == 404
            assert unsupported.json() == {'detail': '不支持的币种：ZZZ'}
            assert client.get('/api/exchange-rates?base=ABCD').status_code == 422

            now[0] += WEEK
            assert client.get('/api/exchange-rates').json()['stale'] is True

            source.write_text('not valid TypeScript ???', encoding='utf-8')
            failed = runtime.ensure_exchange_rate_projection()
            assert failed['status'] == 'error' and failed['retained_revision'] == initial[0]['revision']
            assert service.port == first_port
            assert client.get('/api/exchange-rates').headers[header] == 'typescript'

            broken_calculation = original.read_text(encoding='utf-8').replace('roundRate(rate / rates[base])', '0')
            source.write_text(broken_calculation, encoding='utf-8')
            failed = runtime.ensure_exchange_rate_projection()
            assert failed['status'] == 'error' and failed['retained_revision'] == initial[0]['revision']
            assert service.port == first_port

            source.write_bytes(original.read_bytes() + b'\n// test revision\n')
            replacement = runtime.ensure_exchange_rate_projection()
            assert replacement['status'] == 'started' and replacement['revision'] != initial[0]['revision']
            assert service.port and service.port != first_port
            assert client.get('/api/exchange-rates').headers[header] == 'typescript'

            worker = Process(replacement['pid'])
            assert str(source) in worker.cmdline()
            worker.terminate()
            worker.wait(timeout=5)
            monkeypatch.setattr(api, 'get_exchange_rates', store.snapshot)
            assert client.get('/api/exchange-rates').headers[header] == 'python'
            recovered = runtime.ensure_exchange_rate_projection()
            assert recovered['status'] == 'started' and recovered['revision'] == replacement['revision']
            assert client.get('/api/exchange-rates').headers[header] == 'typescript'
    finally:
        runtime.stop_exchange_rate_projection()

    monkeypatch.setattr(api, 'get_exchange_rates', store.snapshot)
    with TestClient(app) as client:
        response = client.get('/api/exchange-rates')
        assert response.headers[header] == 'python'
        assert response.json() == store.snapshot()


def test_node_web_reads_exchange_rates_and_defers_refresh_to_fastapi(tmp_path, monkeypatch):
    from backend.api.routes.reference_data import exchange_rates as api
    from backend.core.services.launcher import popen_service, run_quiet

    node = shutil.which('node')
    if node is None:
        pytest.skip('Node.js 22.18+ is required')
    version = run_quiet([node, '--version'], capture_output=True, text=True, check=True).stdout.strip()
    if tuple(map(int, version.removeprefix('v').split('.')[:2])) < (22, 18):
        pytest.skip('Node.js 22.18+ is required')

    now = [time.time() - 60]
    fetches = []

    def fetch():
        fetches.append(now[0])
        return rows(1 / 8192) + [{'base': 'USD', 'quote': 'GBP', 'rate': 3 / 8192, 'date': '2026-11-16'}]

    store = ExchangeRateStore(tmp_path / 'rates.json', fetch=fetch, clock=lambda: now[0])

    def refresh():
        try:
            store.refresh()
        except ExchangeRateUnavailable:
            pass

    monkeypatch.setenv('CODEYUN_EXCHANGE_RATES_NODE_ENABLED', '0')
    monkeypatch.setattr(api, 'exchange_rate_store', lambda: store)
    monkeypatch.setattr(api, 'get_exchange_rates', store.snapshot)
    monkeypatch.setattr(api, 'refresh_exchange_rates_if_due', refresh)
    app = FastAPI()
    path = '/api/exchange-rates'
    app.include_router(api.router, prefix=path)
    entry = Path(__file__).resolve().parents[1] / 'services/web/server.mts'
    env = {**os.environ, 'CODEYUN_WEB_EXCHANGE': json.dumps({
        'path': str(store.path), 'refreshSeconds': WEEK, 'retrySeconds': RETRY,
    })}
    header = 'X-CodeYun-Exchange-Rates-Projection'

    with popen_service([node, str(entry), '0', '--owned'], stdin=PIPE, stdout=PIPE, env=env,
                       text=True, encoding='utf-8') as process, requests.Session() as client, TestClient(app) as baseline:
        try:
            ready: Queue[str] = Queue(maxsize=1)
            assert process.stdout is not None
            Thread(target=lambda: ready.put(process.stdout.readline()), daemon=True).start()
            endpoint = f'http://127.0.0.1:{json.loads(ready.get(timeout=5))["port"]}{path}'
            client.trust_env = False

            assert client.get(endpoint, timeout=3).status_code == 503
            assert not store.path.exists() and fetches == []
            assert baseline.get(path).status_code == 503
            assert fetches == [now[0]]
            fresh = store.path.read_bytes()

            cases = [
                ('GET', ''), ('GET', '?base=cNy'), ('GET', '?base=EUR'), ('GET', '?base=GBP'),
                ('GET', '?base=long&base=eur'), ('GET', '?base=eur&base=long'), ('GET', '?base=eur&base'),
                ('GET', '?base=zZz'), ('GET', '?base=aaa%0A'), ('GET', '?base=%ED%A0%80'),
                ('GET', '??base=eur'), ('GET', '?%62ase=EUR'),
                ('POST', '?base=invalid'), ('HEAD', ''), ('OPTIONS', ''),
            ]
            for method, query in cases:
                expected = baseline.request(method, path + query)
                actual = client.request(method, endpoint + query, timeout=3)
                assert actual.status_code == expected.status_code, (method, query)
                assert actual.headers['Content-Type'] == expected.headers['Content-Type']
                assert actual.headers.get('Allow') == expected.headers.get('Allow')
                assert expected.headers.get(header) == ('python' if actual.ok else None)
                assert actual.headers.get(header) == ('typescript' if actual.ok else None)
                assert actual.headers['X-CodeYun-Web-Runtime'] == 'nodejs'
                if method == 'HEAD':
                    assert actual.content == expected.content == b''
                else:
                    assert actual.json() == expected.json(), (method, query)
            assert store.path.read_bytes() == fresh

            for invalid in (b'{broken', b'[]', b' ' * 128_001, fresh.replace(b'"USD": 1.0', b'"USD": true')):
                store.path.write_bytes(invalid)
                assert client.get(endpoint, timeout=3).status_code == 503
                assert store.path.read_bytes() == invalid
                assert client.get(endpoint + '?base=invalid', timeout=3).status_code == 422

            store.path.write_bytes(fresh)
            now[0] -= WEEK + 60
            store.refresh(force=True)
            now[0] += WEEK + 60
            expired = store.path.read_bytes()

            def offline():
                fetches.append(now[0])
                raise OSError('无法连接报价源')

            store.fetch = offline
            assert client.get(endpoint, timeout=3).status_code == 503
            assert client.get(endpoint + '?base=ZZZ', timeout=3).status_code == 503
            assert store.path.read_bytes() == expired and len(fetches) == 2
            fallback = baseline.get(path)
            assert fallback.status_code == 200 and fallback.json()['stale'] is True
            assert len(fetches) == 3

            backoff = store.path.read_bytes()
            actual = client.get(endpoint, timeout=3)
            assert actual.headers[header] == 'typescript'
            assert actual.json() == baseline.get(path).json() == store.snapshot()
            assert actual.json()['stale'] is True and actual.json()['last_error'] == '无法连接报价源'
            assert store.path.read_bytes() == backoff and len(fetches) == 3

            assert process.stdin is not None
            process.stdin.close()
            assert process.wait(timeout=5) == 0
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=5)


def test_weekly_job_is_managed_and_enabled_by_default():
    from backend.core.jobs import scheduler
    from backend.core.jobs.local_runtime import get_local_job_spec
    from backend.core.reference_data.exchange_rates import JOB_TYPE, TASK_KEY
    assert TASK_KEY in scheduler.DEFAULT_ENABLED_TASK_KEYS
    spec = next(item for item in scheduler.BACKGROUND_TASK_SPECS if item.key == TASK_KEY)
    assert spec.schedule_label == '每周一 06:00'
    policy = scheduler._default_background_task_schedule_policy(TASK_KEY)
    assert policy['trigger'] == {'type': 'weekly', 'weekdays': [1], 'time': '06:00'}
    assert get_local_job_spec(JOB_TYPE).resource_key == 'resource:exchange-rates'

import json

import pytest
import requests

from backend.core.skilldep_materials.sites.mooccubex_resume import Resume, URL, validated_prefix


def row(n):
    return (json.dumps({'log_id': str(n), 'user_id': 'U_1', 'problem_id': f'Pm_{n}'}) + '\n').encode()


class Response:
    def __init__(self, body, start, total, *, status=206, validator='"version-1"'):
        self.body, self.status_code = body, status
        self.headers = {'Content-Range': f'bytes {start}-{start + len(body) - 1}/{total}', 'ETag': validator}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def iter_content(self, size):
        yield self.body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(response=self)


class Session:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.headers = {}
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return next(self.responses)


def config(tmp_path):
    return {'material_id': 'sd-f4762ca856bb', 'source_url': 'https://github.com/THU-KEG/MOOCCubeX',
            'out_dir': str(tmp_path / 'formal'), 'manifest_name': 'crawl-manifest.json',
            'interval_seconds': [10, 20], 'list': [{'url': URL}]}


def trial(monkeypatch, tmp_path, limit=1):
    monkeypatch.setenv('SKILLDEP_RESUME_TRIAL', str(limit))
    monkeypatch.setenv('SKILLDEP_RESUME_TRIAL_DIR', str(tmp_path / 'trial'))


def test_trial_limits_requests_and_resume_starts_at_complete_line(monkeypatch, tmp_path):
    trial(monkeypatch, tmp_path)
    cfg = config(tmp_path)
    source = row(1) + row(2) + row(3)
    session = Session([Response(row(1) + row(2)[:10], 0, len(source))])
    runner = Resume(cfg, session=session, registry=object())
    assert runner.run() == 0
    assert len(session.calls) == 1
    assert runner.offset == len(row(1))
    assert not (tmp_path / 'formal').exists()
    assert 'registration' not in runner.state
    entry = next(iter(runner.manifest['files'].values()))
    assert (runner.out / entry['path']).read_bytes() == row(1)

    session2 = Session([Response(row(2) + row(3), len(row(1)), len(source))])
    resumed = Resume(cfg, session=session2)
    assert resumed.run() == 0
    assert resumed.offset == len(source)
    assert session2.calls[0][1]['headers']['Range'].startswith(f'bytes={len(row(1))}-')
    assert session2.calls[0][1]['headers']['If-Range'] == '"version-1"'
    assert len(resumed.manifest['files']) == 2


@pytest.mark.parametrize('body', [b'<html>login</html>\n', b'{"error":"denied"}\n', b'{}\n', b''])
def test_rejects_non_target_data(body):
    with pytest.raises((ValueError, json.JSONDecodeError)):
        validated_prefix(body, eof=True)


def test_partial_record_not_counted_against_cap(monkeypatch, tmp_path):
    trial(monkeypatch, tmp_path, limit=3)
    source = row(1) + row(2)
    session = Session([Response(source[:len(row(1)) + 5], 0, len(source))])
    runner = Resume(config(tmp_path), max_bytes=len(row(1)) + 5, session=session)
    assert runner.run() == 0
    assert len(session.calls) == 1
    assert runner.used() == len(row(1))
    assert runner.state['reason'].startswith('max_bytes')
    assert runner.state['remaining_bytes'] == len(row(2))


def test_retry_obeys_trial_budget_and_original_interval(monkeypatch, tmp_path):
    trial(monkeypatch, tmp_path, limit=2)
    source = row(1) + row(2)
    session = Session([Response(b'server error', 0, len(source), status=503),
                       Response(row(1), 0, len(source))])
    waits = []
    runner = Resume(config(tmp_path), session=session, sleep=waits.append, rand=lambda a, b: a)
    assert runner.run() == 0
    assert len(session.calls) == 2
    assert waits == [60, 10]
    assert runner.offset == len(row(1))
    assert runner.state['reason'] == 'trial_request_limit'


def test_throttle_trips_and_registers_partial_readback(monkeypatch, tmp_path):
    monkeypatch.delenv('SKILLDEP_RESUME_TRIAL', raising=False)
    monkeypatch.delenv('SKILLDEP_RESUME_TRIAL_DIR', raising=False)
    cfg = config(tmp_path)
    formal = tmp_path / 'formal'
    formal.mkdir()
    (formal / cfg['manifest_name']).write_text(json.dumps({'files': {}}), encoding='utf-8')

    class Registry:
        device_id, device_name = 'test', 'test'

        def __init__(self):
            self.trips = []
            self.record = None

        def site_blocks(self):
            return {}

        def put_site_block(self, site, reason):
            self.trips.append((site, reason))
            return {}

        def acquisitions(self, mid):
            return [self.record] if self.record else []

        def register(self, mid, record):
            self.record = record

    hub = Registry()
    session = Session([Response(b'too many requests', 0, 1000, status=429)])
    runner = Resume(cfg, registry=hub, session=session)
    assert runner.run() == 1
    assert len(session.calls) == 1
    assert hub.trips[0][0] == 'aminer'
    assert hub.record['status'] == 'partial'
    assert runner.state['registration']['registered']


@pytest.mark.parametrize('status,validator', [(200, '"version-1"'), (206, '"changed"')])
def test_refuses_ignored_range_or_changed_source(monkeypatch, tmp_path, status, validator):
    trial(monkeypatch, tmp_path)
    source = row(1) + row(2)
    cfg = config(tmp_path)
    first = Resume(cfg, session=Session([Response(row(1), 0, len(source))]))
    assert first.run() == 0
    session = Session([Response(row(2), len(row(1)), len(source), status=status, validator=validator)])
    resumed = Resume(cfg, session=session)
    assert resumed.run() == 1
    assert resumed.offset == len(row(1))
    assert len(resumed.manifest['files']) == 1

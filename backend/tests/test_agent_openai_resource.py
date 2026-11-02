import json
from types import SimpleNamespace

from backend.core.agents import cli


def test_openai_bounded_config_keeps_key_out_of_serialized_config():
    config = cli.load_config()
    assert cli.resolve(config, business='skilldep-materials')['main'] == 'openai'
    original = {'OPENCODE_CONFIG_CONTENT': '{"permission":{"edit":"deny"}}'}
    env = cli.openai_environment(config['resources']['openai'], original, 'synthetic-secret')
    inline = json.loads(env['OPENCODE_CONFIG_CONTENT'])
    assert 'synthetic-secret' not in env['OPENCODE_CONFIG_CONTENT']
    assert 'OPENAI_API_KEY' not in original
    assert inline['agent']['build']['steps'] == 60
    assert inline['permission']['edit'] == 'deny'


def test_openai_failure_never_falls_back_to_another_provider(monkeypatch, tmp_path):
    config = cli.load_config()
    prompt = tmp_path / 'prompt.txt'
    prompt.write_text('bounded task', encoding='utf-8')
    args = SimpleNamespace(role='main', session='', session_provider='', directory=str(tmp_path),
                           prompt_file=str(prompt), timeout=30)
    monkeypatch.setattr(cli, 'bootstrap', lambda c: None)
    monkeypatch.setattr(cli, 'read_openai_resource_key', lambda c: 'synthetic-secret')
    calls = []
    def run(driver, argv, env, directory, timeout, opts):
        calls.append(argv)
        return {'ok': False, 'status': 'agent_error', 'session_id': 's'}
    monkeypatch.setattr(cli, '_run_cli', run)
    monkeypatch.setattr(cli, 'ds_agent_routes', lambda *a: (_ for _ in ()).throw(AssertionError('DS called')))
    result = cli.execute(args, config, cli.resolve(config, business='skilldep-materials'))
    assert not result['ok'] and len(calls) == 1
    assert calls[0][calls[0].index('--model') + 1] == 'openai-official/gpt-6-luna'
    assert result['attempts'][0]['provider'] == 'openai-official'


def test_queue_cutover_preserves_adapter_and_failure_allowance(monkeypatch, tmp_path):
    from backend.core.skilldep_materials import resume_queue as q
    (tmp_path / 'adapters').mkdir()
    adapter = tmp_path / 'adapters' / 'sd-one.json'
    adapter.write_text('{"argv":["python","-m","existing.adapter"]}', encoding='utf-8')
    state = {'materials': {
        'sd-one': {'running': True, 'kind': 'adapter', 'writer': 'ds', 'failures': 1},
        'sd-two': {'running': True, 'kind': 'crawl', 'writer': 'ds'},
        'sd-three': {'running': True, 'kind': 'adapter', 'writer': 'openai'}}}
    q._wj(tmp_path / 'state.json', state)
    monkeypatch.setattr(q, 'queue_dir', lambda: tmp_path)
    monkeypatch.setattr(q, '_alive', lambda *a: False)
    assert q.migrate_writers()['stopped'] == ['sd-one']
    after = q._rj(tmp_path / 'state.json', {})['materials']
    assert after['sd-one']['failures'] == 1 and after['sd-one']['verify'] == 'pending'
    assert after['sd-two']['running'] and after['sd-three']['running'] and adapter.exists()


def test_finalize_command_never_starts_an_agent(tmp_path):
    from backend.core.skilldep_materials.auto_finalize_queue import build_command
    cmd = build_command({'tier': 'api', 'material_id': 'sd-one', 'local_dir': str(tmp_path)}, tmp_path / 'unused')
    assert cmd[1:3] == ['-m', 'backend.core.skilldep_materials.api_finalize']
    assert '--business' not in cmd and '--target' in cmd

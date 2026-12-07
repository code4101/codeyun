from backend.core.runtime.lingnet_supplier_profiles import FORMAT, supplier_profile_settings


def test_primary_supplier_keeps_the_first_generation_label(monkeypatch, tmp_path):
    codex_home = tmp_path / 'native-codex'
    codex_home.mkdir()
    executable = tmp_path / 'codex.js'
    executable.touch()
    runtime = {'LINGNET_CODEX_HOME': str(codex_home), 'LINGNET_CODEX_EXECUTABLE': str(executable),
               'LINGNET_CODEX_MODEL': 'gpt-6.2-astra'}
    monkeypatch.setattr('backend.core.runtime.lingnet_supplier_profiles.same_codex_account', lambda *_: True)
    plan = {'format': FORMAT, 'sourceDigest': 'a' * 64, 'harnesses': {'codex': {
        'home': str(codex_home), 'executable': str(executable), 'profiles': [{
            'id': 'default', 'resource': 'account:codex', 'label': 'ChatGPT 账号',
            'models': ['gpt-6.2-astra'], 'efforts': {}}]}}}
    additions, mapping = supplier_profile_settings(plan, runtime, tmp_path / 'prepared', create=True)
    assert mapping['codex'] == {'account:codex': 'default'}
    assert additions['LINGNET_CODEX_LABEL'] == 'ChatGPT 账号'

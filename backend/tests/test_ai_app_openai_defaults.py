"""OpenAI defaults, system credential routing and explicit DS cutover."""
from types import SimpleNamespace

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine

from backend.core.ai import app_config as config
from backend.core.ai.chat import AiProviderConfig, get_ai_provider
from backend.models import AppSetting


APPS = ('codex-diary', 'codex-daily-summary', 'skill-book-translation', 'library-qa',
        'note-sheet-clockin-link-detection', 'note-sheet-excel-import', 'fanxiu-pseudocode',
        'fanxiu-game-macro-annotation', 'attendance-precheck')


@pytest.fixture
def session():
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    AppSetting.__table__.create(engine)
    with Session(engine) as value:
        yield value
    engine.dispose()


@pytest.mark.parametrize('app', APPS)
def test_default_resolves_system_openai_for_users_and_background_jobs(session, monkeypatch, app):
    provider = config.AI_APP_OPENAI_PROVIDER
    model = config.AI_APP_OPENAI_MODEL
    saved = config.get_user_ai_app_config(session, 1, app)
    assert (saved['provider'], saved['model']) == (provider, model)
    calls = []

    def resolve(**kwargs):
        calls.append(kwargs['provider_id'])
        return {'base_url': 'https://api.openai.com/v1', 'api_key': 'test-key',
                'system_resource_id': f'ai.provider.{provider}',
                'extra_providers': (AiProviderConfig(
                    id=provider, label='OpenAI', kind='openai_compatible',
                    base_url='https://api.openai.com/v1', default_model=model,
                    timeout_seconds=120, api_key='test-key', supports_stream=True,
                    supports_vision=True, requires_api_key=True, configured=True, models=(model,)),)}

    monkeypatch.setattr(config, 'resolve_system_ai_resource', resolve)
    monkeypatch.setattr(config, 'read_official_ds_key', lambda: pytest.fail('DS credentials must not be read'))
    for user in (None, SimpleNamespace(id=1)):
        runtime = config.resolve_ai_app_runtime_config(session=session, current_user=user, app_id=app)
        assert runtime['resource'] == 'openai' and runtime['resource_scope'] == 'system'
        assert runtime['model'] == model
        actual = get_ai_provider(runtime['provider'], base_url=runtime['base_url'],
                                 api_key=runtime['api_key'], extra_providers=runtime['extra_providers'])
        assert actual.configured and actual.base_url == 'https://api.openai.com/v1'
    assert calls == [provider, provider]


@pytest.mark.parametrize('runtime', [
    {'base_url': 'https://api.openai.com/v1', 'api_key': ''},
    {'base_url': 'https://api.deepseek.com/v1', 'api_key': 'test-key'},
])
def test_missing_or_wrong_openai_resource_fails_without_ds_fallback(session, monkeypatch, runtime):
    monkeypatch.setattr(config, 'resolve_system_ai_resource', lambda **kwargs: runtime)
    monkeypatch.setattr(config, 'read_official_ds_key', lambda: pytest.fail('DS fallback forbidden'))
    with pytest.raises(config.AiAppConfigError, match='OpenAI'):
        config.resolve_ai_app_runtime_config(session=session, current_user=None, app_id='library-qa')


def test_migration_preserves_disabled_and_custom_selections_and_is_idempotent(session):
    for app in APPS:
        config.save_user_ai_app_config(session, 1, app, enabled=False, provider='ds', model='deepseek-flash')
    config.save_user_ai_app_config(session, 1, 'library-qa', provider='openrouter', model='chosen-model')
    assert set(config.migrate_openai_app_defaults(session, 1)) == set(APPS) - {'library-qa'}
    assert config.migrate_openai_app_defaults(session, 1) == []
    for app in set(APPS) - {'library-qa'}:
        saved = config.get_user_ai_app_config(session, 1, app)
        assert saved['provider'] == config.AI_APP_OPENAI_PROVIDER and not saved['enabled']
    assert config.get_user_ai_app_config(session, 1, 'library-qa')['provider'] == 'openrouter'
    # A later explicit selection remains possible; migration isn't permanent coercion.
    assert config.save_user_ai_app_config(session, 1, 'library-qa', provider='ds')['provider'] == 'ds'


def test_reset_and_former_codex_default_use_openai(session):
    saved = config.save_user_ai_app_config(session, 1, 'library-qa', provider='', model='')
    assert saved['provider'] == config.AI_APP_OPENAI_PROVIDER
    config.save_user_ai_app_config(session, 1, 'codex-daily-summary', provider='codex-cli')
    assert 'codex-daily-summary' in config.migrate_openai_app_defaults(session, 1)
    assert config.get_user_ai_app_config(session, 1, 'codex-daily-summary')['provider'] == config.AI_APP_OPENAI_PROVIDER


def test_background_daily_summary_uses_shared_runtime_without_user(session, monkeypatch):
    from backend.core.codex import sessions
    calls = []

    def resolve(**kwargs):
        calls.append(kwargs)
        return {'provider': config.AI_APP_OPENAI_PROVIDER, 'model': config.AI_APP_OPENAI_MODEL,
                'base_url': 'https://api.openai.com/v1', 'api_key': 'test-key', 'extra_providers': ()}

    monkeypatch.setattr(sessions, 'resolve_ai_app_runtime_config', resolve)
    runtime = sessions._resolve_codex_daily_summary_runtime_config(session, None)
    assert runtime['provider_id'] == config.AI_APP_OPENAI_PROVIDER
    assert runtime['api_key'] == 'test-key'
    assert calls[0]['current_user'] is None
    assert calls[0]['app_id'] == 'codex-daily-summary'


def test_former_cc_routes_migrate_without_reenabling_disabled_apps(session):
    for app in config._RETIRED_CC_APP_IDS:
        saved = config.save_user_ai_app_config(session, 1, app, enabled=False, provider='cc', model='claude-opus-5-5')
        assert saved['provider'] == config.AI_APP_OPENAI_PROVIDER
        assert saved['model'] == config.AI_APP_OPENAI_MODEL
        assert saved['enabled'] is False

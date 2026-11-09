"""Retired inference is rejected before I/O, including override/stream paths."""
import pytest

from backend.core.ai import chat


@pytest.mark.parametrize('url', [
    'https://hahamodel.com/v1',
    'https://API.HAHAMODEL.COM./v1',
    'hahamodel.com/v1',
])
@pytest.mark.parametrize('streaming', [False, True])
def test_retired_endpoint_cannot_bypass_by_renaming_or_override(monkeypatch, url, streaming):
    provider = chat.AiProviderConfig(
        id='renamed', label='Renamed', kind='openai_compatible',
        base_url='https://api.openai.com/v1', default_model='test',
        timeout_seconds=10, api_key='test', supports_stream=True,
        supports_vision=False, requires_api_key=True, configured=True, models=(),
    )
    monkeypatch.setattr(chat, '_build_provider_map', lambda *args: {'renamed': provider})
    monkeypatch.setattr(chat.requests, 'post', lambda *args, **kwargs: pytest.fail('must not send inference'))
    kwargs = dict(provider_id='renamed', base_url=url, messages=[{'role': 'user', 'content': 'test'}])
    with pytest.raises(chat.OllamaClientError, match='hahamodel 已停用'):
        if streaming:
            list(chat.stream_chat_with_provider(**kwargs))
        else:
            chat.chat_with_provider(**kwargs)


@pytest.mark.parametrize('provider', ['custom-hahamodel', 'custom-hahamodel-gpt'])
def test_any_app_saved_retired_selection_migrates_to_official_openai(monkeypatch, provider):
    from backend.core.ai import app_config as apps
    result = apps._coerce_app_config_for_app('library-qa', {'provider': provider, 'model': 'old', 'enabled': False})
    assert result == {'provider': apps.AI_APP_OPENAI_PROVIDER, 'model': apps.AI_APP_OPENAI_MODEL, 'enabled': False}

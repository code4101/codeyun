"""OpenAI 兼容请求：Claude 模型缺省补 max_tokens（hahamodel 等网关要求必填），其他模型不变。"""
from __future__ import annotations

import pytest

from backend.core.ai import chat
from backend.core.ai.chat import (
    OPENAI_COMPAT_CLAUDE_DEFAULT_MAX_TOKENS,
    AiProviderConfig,
    _apply_default_max_tokens,
    _chat_with_openai_compatible,
    _stream_chat_with_openai_compatible,
)


def _provider() -> AiProviderConfig:
    return AiProviderConfig(
        id="custom-hahamodel",
        label="hahamodel",
        kind="openai_compatible",
        base_url="https://gateway.example/v1",
        default_model="claude-haiku-5-5",
        timeout_seconds=30.0,
        api_key="sk-test",
        supports_stream=True,
        supports_vision=False,
        requires_api_key=True,
        configured=True,
        models=("claude-haiku-5-5", "gpt-6-astra"),
    )


class _FakeResponse:
    status_code = 200

    def json(self):
        return {"model": "m", "choices": [{"message": {"content": "hi"}, "finish_reason": "stop"}]}

    def iter_lines(self, decode_unicode=False):
        yield 'data: {"choices": [{"delta": {"content": "hi"}}]}'
        yield ""
        yield "data: [DONE]"
        yield ""

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


@pytest.fixture
def captured(monkeypatch):
    payloads: list[dict] = []

    def fake_post(url, json=None, **kwargs):
        payloads.append(json)
        return _FakeResponse()

    monkeypatch.setattr(chat.requests, "post", fake_post)
    return payloads


@pytest.mark.parametrize("model", ["claude-haiku-5-5", "anthropic/claude-opus-5-5"])
def test_claude_requests_get_default_max_tokens(captured, model):
    _chat_with_openai_compatible(_provider(), messages=[{"role": "user", "content": "hi"}], model=model,
        system_prompt=None, temperature=None)
    list(_stream_chat_with_openai_compatible(_provider(), messages=[{"role": "user", "content": "hi"}], model=model,
        system_prompt=None, temperature=None))
    assert [payload["max_tokens"] for payload in captured] == [OPENAI_COMPAT_CLAUDE_DEFAULT_MAX_TOKENS] * 2
    assert OPENAI_COMPAT_CLAUDE_DEFAULT_MAX_TOKENS == 8192


def test_other_models_untouched(captured):
    _chat_with_openai_compatible(_provider(), messages=[{"role": "user", "content": "hi"}], model="gpt-6-astra",
        system_prompt=None, temperature=None)
    assert "max_tokens" not in captured[0]


def test_explicit_max_tokens_is_kept():
    payload = {"model": "claude-haiku-5-5", "max_tokens": 1024}
    _apply_default_max_tokens(payload)
    assert payload["max_tokens"] == 1024


def test_official_openai_resource_applies_reasoning_to_stream_and_tool_calls(captured):
    from dataclasses import replace
    provider = replace(_provider(), resource='openai', base_url='https://api.openai.com/v1')
    _chat_with_openai_compatible(provider, messages=[{'role': 'user', 'content': 'hi'}],
                                model='gpt-6-luna', system_prompt=None, temperature=0.3,
                                tools=[], tool_choice='auto')
    list(_stream_chat_with_openai_compatible(provider, messages=[{'role': 'user', 'content': 'hi'}],
                                             model='gpt-6-luna', system_prompt=None, temperature=0))
    for payload in captured:
        assert 'temperature' not in payload and payload['reasoning_effort'] == 'low'
    assert captured[0]['tools'] == [] and captured[0]['tool_choice'] == 'auto'

"""Only official DS owns raw context; every CC delegation is fresh and translated."""
import copy
import json
from types import SimpleNamespace
import threading

import pytest

from backend.core.ai import privacy, steward


@pytest.fixture
def setup(monkeypatch, tmp_path):
    monkeypatch.setattr(privacy, "_root", lambda: tmp_path / "ai" / "privacy")
    def extract(**kwargs):
        assert kwargs["provider_id"] == "ds"
        text = kwargs["messages"][0]["content"]
        return {"provider": "deepseek-official", "content": json.dumps({"entities": [
            {"value": value, "kind": kind} for value, kind in
            [("original-secret", "PASSWORD"), ("李小明", "PERSON"), ("new-result-secret", "TOKEN")]
            if value in text]})}
    monkeypatch.setattr(privacy, "chat_with_provider", extract)


def reply(content):
    return {"provider": "deepseek-official", "content": content}


def delegate(task, call_id="call-1"):
    call = {"id": call_id, "type": "function", "function": {
        "name": "delegate_cc", "arguments": json.dumps({"task": task}, ensure_ascii=False)}}
    return {"provider": "deepseek-official", "content": "", "tool_calls": [call],
            "message": {"role": "assistant", "content": "", "tool_calls": [call]}}


def test_general_chat_stays_with_ds(setup, monkeypatch):
    monkeypatch.setattr(steward, "chat_with_provider", lambda **kw: reply("你好，我可以帮你。"))
    monkeypatch.setattr(steward, "run_agent", lambda **kw: pytest.fail("Chat must not delegate"))
    state = {}
    answer = steward.respond(state, "你好", request_id="1", checkpoint=lambda _: None, allow_execution=True)
    assert answer == "你好，我可以帮你。"
    assert steward.respond(state, "你好", request_id="1", checkpoint=lambda _: None, allow_execution=True) == answer


def test_old_raw_context_quotes_and_results_never_enter_cc(setup, monkeypatch):
    state = {}
    calls = []
    responses = iter([reply("记住了。"), delegate("为李小明使用original-secret执行登录"), reply("已经完成。"),
                      delegate("使用new-result-secret查询结果", "call-2"), reply("查询完成。")])
    def ds(**kwargs):
        assert kwargs["provider_id"] == "ds"
        calls.append(copy.deepcopy(kwargs["messages"]))
        return next(responses)
    monkeypatch.setattr(steward, "chat_with_provider", ds)
    delegated = []
    def cc(**kwargs):
        delegated.append(kwargs)
        assert kwargs["resource"] == "cc"
        assert "session_id" not in kwargs and "session_provider" not in kwargs
        for private in ["李小明", "original-secret", "new-result-secret", "DS_ONLY_HISTORY"]:
            assert private not in kwargs["prompt"]
        return {"ok": True, "text": "执行成功，结果new-result-secret", "session_id": "never-resume-this"}
    monkeypatch.setattr(steward, "run_agent", cc)
    persist = lambda _: None
    steward.respond(state, 'DS_ONLY_HISTORY 引用姓名李小明，密码original-secret', request_id="1", checkpoint=persist, allow_execution=True)
    steward.respond(state, "帮我登录", request_id="2", checkpoint=persist, allow_execution=True)
    steward.respond(state, "继续查结果", request_id="3", checkpoint=persist, allow_execution=True)
    assert len(delegated) == 2
    assert "original-secret" in json.dumps(calls, ensure_ascii=False)  # trusted DS keeps full context
    assert "PASSWORD_0001" in delegated[0]["prompt"]
    assert "TOKEN_0001" in delegated[1]["prompt"]


def test_cc_crash_does_not_replay_operation(setup, monkeypatch):
    responses = iter([delegate("执行一次操作"), reply("上次操作结果需要先核验。")])
    monkeypatch.setattr(steward, "chat_with_provider", lambda **kw: next(responses))
    counter = []
    def crash(**kwargs):
        counter.append(kwargs)
        raise RuntimeError("original-secret must not enter logged errors")
    monkeypatch.setattr(steward, "run_agent", crash)
    state = {}
    with pytest.raises(steward.StewardError, match="cc_execution_needs_reconciliation") as exc:
        steward.respond(state, "执行", request_id="1", checkpoint=lambda _: None, allow_execution=True)
    assert "original-secret" not in str(exc.value)
    assert steward.respond(state, "执行", request_id="1", checkpoint=lambda _: None,
                           allow_execution=True) == "上次操作结果需要先核验。"
    assert len(counter) == 1


def test_same_delegation_is_not_executed_twice(setup, monkeypatch):
    responses = iter([delegate("执行一次"), delegate("执行一次", "call-2"), reply("完成")])
    monkeypatch.setattr(steward, "chat_with_provider", lambda **kw: next(responses))
    counter = []
    monkeypatch.setattr(steward, "run_agent", lambda **kw: counter.append(kw) or {"ok": True, "text": "完成"})
    steward.respond({}, "执行", request_id="1", checkpoint=lambda _: None, allow_execution=True)
    assert len(counter) == 1


def test_model_cannot_grant_execution_authority(setup, monkeypatch):
    responses = iter([delegate("执行不获授权的操作"), reply("需要所有者授权。")])
    monkeypatch.setattr(steward, "chat_with_provider", lambda **kw: next(responses))
    monkeypatch.setattr(steward, "run_agent", lambda **kw: pytest.fail("No execution authority"))
    assert steward.respond({}, "执行", request_id="1", checkpoint=lambda _: None, allow_execution=False) == "需要所有者授权。"


def test_wrong_ds_provider_is_rejected(setup, monkeypatch):
    monkeypatch.setattr(steward, "chat_with_provider", lambda **kw: {"provider": "opencode-go", "content": "bad"})
    with pytest.raises(steward.StewardError, match="requires_official"):
        steward.respond({}, "你好", request_id="1", checkpoint=lambda _: None, allow_execution=True)











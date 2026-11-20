"""Reading policies update without replaying model/tools or changing Passage identity."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import threading
from types import SimpleNamespace
import pytest
from backend.core.library import reader_qa as qa
from backend.core.library.reader_qa import select_context as imported_select
from backend.core.services.local_functions import LocalFunctions

SOURCE = "backend/core/library/reading_policy.py"
EXPORTS = ("question_terms","relevance","excerpt","html_passages","select_context","bounded_history","prepare_messages")

@pytest.fixture
def policy(tmp_path, monkeypatch):
    path=tmp_path/SOURCE
    path.parent.mkdir(parents=True)
    original=(Path(__file__).resolve().parents[2]/SOURCE).read_text(encoding="utf-8")
    path.write_text(original,encoding="utf-8")
    loader=LocalFunctions(SOURCE,{name:getattr(qa,name) for name in EXPORTS},root=tmp_path)
    loader.snapshot()
    monkeypatch.setattr(qa,"_policy",loader)
    return loader,path,original

def context():
    return imported_select("书","章节",[qa.Passage("章节","太阳","a")],{"a"},"能源")

def updated(original):
    return original.replace('书名：','新版书名：').replace('你是图书馆阅读助手','你是新版图书馆阅读助手')

def test_shared_imports_failure_recovery_and_contracts(policy):
    loader,path,original=policy
    passage_type=qa.Passage
    before=context()
    path.write_text(updated(original),encoding="utf-8")
    assert loader.describe()["state"]=="pending"
    assert context()["text"].startswith("新版书名：")
    assert isinstance(qa.html_passages("<p>正文</p>",[])[0],passage_type)
    for invalid in ("invalid !!!",original.replace("def relevance(passage:", "def relevance(renamed:")):
        path.write_text(invalid,encoding="utf-8")
        assert context()["text"].startswith("新版书名：")
        assert loader.describe()["state"]=="rejected"
    path.write_text(original,encoding="utf-8")
    assert context()==before
    assert "今天是 2026-11-15" in qa.prepare_messages(before,"能源",[],"2026-11-15")[0]

def test_inflight_answer_pins_prompt_and_does_not_replay_model_or_tools(policy,monkeypatch):
    from backend.core.ai import chat
    from backend.core.web_content import reading as reading_web
    loader,path,original=policy
    entered,release=threading.Event(),threading.Event()
    prompts=[]; searches=[]
    def model(**kwargs):
        prompts.append(kwargs["system_prompt"])
        if len(prompts)==1:
            entered.set();assert release.wait(5)
            calls=[{"id":"once","type":"function","function":{"name":"web_search","arguments":'{"query":"公开能源"}'}}]
            return {"tool_calls":calls,"message":{"role":"assistant","tool_calls":calls}}
        return {"content":"回答[1]"}
    monkeypatch.setattr(chat,"get_ai_provider",lambda *args,**kwargs:SimpleNamespace(kind="openai_compatible"))
    monkeypatch.setattr(chat,"chat_with_provider",model)
    def search(query):
        searches.append(query)
        return [{"url":"https://example.org/evidence","title":"证据","text":"公开资料"}]
    monkeypatch.setattr(reading_web,"search_web",search)
    runtime=dict(provider="test",base_url=None,api_key=None,extra_providers=(),model="test")
    with ThreadPoolExecutor() as pool:
        pending=pool.submit(qa.answer_question,context(),"能源",[],runtime)
        try:
            assert entered.wait(3)
            path.write_text(updated(original),encoding="utf-8")
            assert "新版图书馆" in qa.prepare_messages(context(),"能源",[],"2026-11-15")[0]
        finally:release.set()
        assert pending.result()["answer"]=="回答[1]"
    assert len(prompts)==2 and prompts[0]==prompts[1] and "新版图书馆" not in prompts[0]
    assert searches==["公开能源"]
    qa.answer_question(context(),"能源",[],runtime)
    assert len(prompts)==3 and "新版图书馆" in prompts[-1]

def test_execution_failure_is_not_a_retry(policy,monkeypatch):
    from backend.core.ai import chat
    calls=[]
    monkeypatch.setattr(chat,"get_ai_provider",lambda *a,**k:SimpleNamespace(kind="openai_compatible"))
    def fail(**kwargs):
        calls.append(1);raise RuntimeError("provider disconnected")
    monkeypatch.setattr(chat,"chat_with_provider",fail)
    runtime=dict(provider="test",base_url=None,api_key=None,extra_providers=(),model="test")
    with pytest.raises(RuntimeError,match="provider disconnected"):
        qa.answer_question(context(),"能源",[],runtime)
    assert calls==[1]

from types import SimpleNamespace

from backend.core.messaging.wechat_vision import official


def test_profile_wait_reacquires_entire_tree_after_a_stale_text_control(monkeypatch):
    document = SimpleNamespace(Name='量子位')
    reads = []
    monkeypatch.setattr(official, 'page_document', lambda *args: document)
    def read(hwnd, doc):
        reads.append(doc)
        if len(reads) == 1:
            raise official.COMError(-2147220991, 'stale child control', None)
        return official.PageText(hwnd, '量子位', official.PROFILE_URL, [(None, '全部')])
    monkeypatch.setattr(official, 'page_texts', read)
    monkeypatch.setattr(official.time, 'sleep', lambda seconds: None)
    result = official.wait_profile_page(SimpleNamespace(appex_opened=lambda: [1]), '量子位')
    assert result.name == '量子位' and len(reads) == 2


def test_article_text_must_be_stable_under_the_same_url(monkeypatch):
    current = ['https://mp.weixin.qq.com/s/first']
    reads = []
    def read_text(count):
        reads.append(count)
        if len(reads) == 2:
            current[0] = 'https://mp.weixin.qq.com/s/second'
        return '标题\n正文'
    document = SimpleNamespace(Name='标题', GetTextPattern=lambda: SimpleNamespace(
        DocumentRange=SimpleNamespace(GetText=read_text)))
    monkeypatch.setattr(official, 'page_document', lambda *args: document)
    monkeypatch.setattr(official, '_document_url', lambda doc: current[0])
    monkeypatch.setattr(official.time, 'sleep', lambda seconds: None)
    result = official.wait_article(SimpleNamespace(appex_opened=lambda: [1]), 1, '标题', stable=0)
    assert result['observed_url'].endswith('/second') and len(reads) == 4

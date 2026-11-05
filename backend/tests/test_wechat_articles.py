import socket
from types import SimpleNamespace

import pytest

from backend.core.messaging import wechat_articles as articles


URL='https://mp.weixin.qq.com/s?__biz=abc&mid=12&idx=1&sn=def'


@pytest.fixture(autouse=True)
def cache(tmp_path, monkeypatch):
    monkeypatch.setattr(articles,'get_settings',lambda:SimpleNamespace(data_dir=tmp_path))


def test_share_identity_discards_browser_credentials_and_matches_exact_article():
    assert articles.canonical_url(URL+'&key=secret&uin=123&pass_ticket=secret#rd')==URL
    event={'message_type':49,'text':'<msg><appmsg><type>5</type><url>'+URL.replace('&','&amp;')+'</url></appmsg></msg>'}
    assert articles.message_links(event)==[URL]
    assert articles.message_links({'message_type':49,'text':'<msg><appmsg><type>57</type><url>https://example.com</url></appmsg></msg>'})==[]
    assert articles.message_links({'message_type':1,'text':'网址 https://example.com/a。'})==['https://example.com/a']


def test_reordered_article_identity_reuses_capture_without_network(monkeypatch):
    reordered = 'https://mp.weixin.qq.com/s?sn=def&idx=1&mid=12&__biz=abc&scene=126'
    assert articles.canonical_url(reordered) == URL
    articles.record_browser_article(URL, '文章标题\n' + '完整正文。' * 30,
        observed_url=reordered, title='文章标题', scope='bot')
    monkeypatch.setattr(articles, '_fetch_html', lambda *a: pytest.fail('同一文章不应再次请求'))
    assert articles.read_article(reordered, scope='bot')['cached']
    with pytest.raises(ValueError, match='Ambiguous'):
        articles.canonical_url(URL + '&mid=99')


def test_success_is_cached_failure_retryable_and_context_preserves_input(monkeypatch):
    calls=[]
    def fetch(url):
        calls.append(url)
        return '<h1>正文标题</h1><article>'+'真正正文 '*100+'</article>'
    monkeypatch.setattr(articles,'_fetch_html',fetch)
    message={'seq':1,'message_type':1,'text':'请读 https://example.com/a'}
    result=articles.article_context([message],'account')
    assert '真正正文' in result[0]['text'] and '全文文件=' in result[0]['text']
    assert message['text']=='请读 https://example.com/a'
    assert articles.read_article('https://example.com/a',scope='account')['cached']
    assert len(calls)==1
    monkeypatch.setattr(articles,'_fetch_html',lambda _:'<p>当前环境异常 完成验证后即可继续访问</p>')
    assert articles.read_article(URL,scope='account')['status']=='needs_browser'
    monkeypatch.setattr(articles,'_fetch_html',lambda _:'<h1>文章</h1><div id="js_content">'+'正文内容 '*100+'</div>')
    assert articles.read_article(URL,scope='account')['status']=='ok'


def test_browser_capture_accepts_uia_title_spacing(monkeypatch):
    monkeypatch.setattr(articles, '_save', lambda result, scope: result)
    text = '第四届２１天止观\n即将开营\n' + '课程正文。' * 25
    assert articles.record_browser_article(URL, text, observed_url=URL,
        title='第四届21天止观 即将开营', scope='a')['text'] == text
    with pytest.raises(ValueError, match='mismatched'):
        articles.record_browser_article(URL, text, observed_url=URL, title='另一篇文章', scope='a')


def test_browser_capture_requires_matching_url_title_and_account_scope(monkeypatch):
    text='文章标题\n'+'通过微信读取的真实正文 '*50
    saved=articles.record_browser_article(URL,text,observed_url=URL+'&key=credential',title='文章标题',scope='a')
    assert saved['source']=='wechat-browser-uia' and 'credential' not in str(saved)
    with pytest.raises(ValueError,match='match'):
        articles.record_browser_article(URL,text,observed_url=URL.replace('mid=12','mid=99'),title='文章标题',scope='a')
    monkeypatch.setattr(articles,'_fetch_html',lambda _:b'not an article')
    assert articles.read_article(URL,scope='a')['cached']
    assert articles.read_article(URL,scope='b')['status']=='needs_browser'
    with pytest.raises(ValueError):
        articles.record_browser_article(URL,'文章标题 当前环境异常 '+'x'*100,observed_url=URL,title='文章标题',scope='a')


def test_private_network_targets_and_malformed_links_fail_closed(monkeypatch):
    monkeypatch.setattr(socket,'getaddrinfo',lambda *args:[(None,None,None,None,('127.0.0.1',443))])
    with pytest.raises(ValueError,match='public internet'):
        articles._public_target('https://example.com')
    result=articles.article_context([{'message_type':1,'text':'https://name:password@example.com'}],'a')
    assert result[0]['articles'][0]['status']=='error'


def test_wechat_fetch_keeps_full_link_and_reports_unsupported_hosts(monkeypatch):
    full='http://mp.weixin.qq.com/s?__biz=abc&mid=12&idx=1&sn=def&chksm=c1&scene=126&key=secret&pass_ticket=p#rd'
    assert articles.fetch_url(full)=='https://mp.weixin.qq.com/s?__biz=abc&mid=12&idx=1&sn=def&chksm=c1&scene=126'
    assert articles.fetch_url('https://Example.com/a?x=1#f')=='https://example.com/a?x=1'
    calls=[]
    def fetch(url):
        calls.append(url)
        return ('<h1 id="activity-name">题</h1><div id="js_content"><img data-src="https://mmbiz.qpic.cn/1">'
                +'正文内容 '*100+'<img src="data:x"></div>')
    monkeypatch.setattr(articles,'_fetch_html',fetch)
    result=articles.read_article(full,scope='a')
    assert result['status']=='ok' and result['url']==URL and result['images']==['https://mmbiz.qpic.cn/1']
    assert calls==[articles.fetch_url(full)] and 'secret' not in str(result)
    assert articles.read_article('https://work.weixin.qq.com/x',scope='a')['status']=='unsupported'
    assert articles.read_article('https://m.lanrensms.com/x',scope='a')['reason']=='unsupported_host:lanrensms'
    assert calls==[articles.fetch_url(full)]


def test_same_host_requests_are_spaced(monkeypatch):
    now=[1000.0]
    sleeps=[]
    monkeypatch.setattr(articles.time,'time',lambda:now[0])
    monkeypatch.setattr(articles.time,'sleep',lambda s:(sleeps.append(s),now.__setitem__(0,now[0]+s)))
    articles._throttle('mp.weixin.qq.com')
    now[0]+=1
    articles._throttle('mp.weixin.qq.com')
    articles._throttle('example.com')
    assert sleeps==[2.0]

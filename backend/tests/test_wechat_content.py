import threading

from backend.core.messaging.wechat_content import MessageContentResolver, attachments_loading
from backend.core.messaging.wechat_direct.compose import render_event


def test_quote_loads_old_forward_and_injects_its_readable_images():
    source = {'local_id': 5, 'timestamp': 1, 'message_type': (19 << 32) | 49,
              'text': '<msg><appmsg><type>19</type><title>转发</title></appmsg></msg>'}
    reply = {'local_id': 10, 'timestamp': 30_000, 'message_type': '49',
             'text': '<msg><appmsg><type>57</type><title>请核查</title>'
                     '<refermsg><type>49</type><svrid>123</svrid></refermsg></appmsg></msg>'}
    calls = []
    release = threading.Event()

    def load(account, chat, local_id):
        calls.append((account, chat, local_id))
        assert release.wait(3)
        return {'status': 'failed', 'error': '另一个附件未下载',
                'files': [{'path': 'readable.png'}]}

    resolver = MessageContentResolver(
        clock=lambda: 30_000, attachment_reader=load,
        quote_reader=lambda account, chat, server_id: source if (account, chat, server_id) == ('bot', 'room', 123) else None,
    )
    try:
        def enrich():
            return resolver.enrich([reply], 'bot', 'room', private=False)

        assert attachments_loading(enrich())
        next(iter(resolver.quote_jobs.values())).result(timeout=3)
        assert attachments_loading(enrich())
        release.set()
        next(iter(resolver.attachment_jobs.values()))[0].result(timeout=3)
        enriched = enrich()
        assert not attachments_loading(enriched)
        images = []
        text = render_event(enriched[0], images)
        assert '请核查' in text and '转发' in text and '另一个附件未下载' in text
        assert images == ['readable.png']
        assert calls == [('bot', 'room', 5)]
    finally:
        release.set()
        resolver.close()


def test_slow_article_does_not_block_other_messages_and_can_be_reused():
    entered,release,finished=threading.Event(),threading.Event(),threading.Event()
    def read(messages,account):
        entered.set()
        assert release.wait(5)
        finished.set()
        return [{**messages[0],'text':'真实正文','articles':[{'status':'ok'}]}]
    resolver=MessageContentResolver(voice_reader=lambda messages,*_:messages,article_reader=read)
    article={'seq':1,'message_type':1,'text':'https://example.com/article'}
    plain={'seq':2,'message_type':1,'text':'另外一个问题'}
    try:
        first=resolver.enrich([article,plain],'account','chat',private=True)
        assert entered.wait(2)
        assert not finished.is_set() and first[1]==plain
        assert '正在后台准备' in first[0]['text']
        assert article['text']=='https://example.com/article'
        release.set()
        # Await the owned job deterministically; application enrich never waits.
        next(iter(resolver.jobs.values()))[0].result(timeout=3)
        assert resolver.enrich([article],'account','chat',private=True)[0]['text']=='真实正文'
    finally:
        release.set()
        resolver.close()

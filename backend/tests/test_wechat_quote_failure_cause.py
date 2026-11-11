from backend.core.messaging.wechat_content import MessageContentResolver, required_material_error


def test_archive_read_failure_is_not_reported_as_missing_original():
    def unavailable(*args):
        raise OSError('archive temporarily unavailable')
    resolver = MessageContentResolver(quote_reader=unavailable, clock=lambda: 100)
    message = {'local_id': 1, 'timestamp': 100, 'message_type': 49,
        'text': '<msg><appmsg><type>57</type><title>看原文件</title><refermsg><svrid>123</svrid></refermsg></appmsg></msg>'}
    try:
        resolver.enrich([message], 'bot', 'room', private=False)
        future = next(iter(resolver.quote_jobs.values()))
        try:
            future.result(timeout=3)
        except OSError:
            pass
        messages = resolver.enrich([message], 'bot', 'room', private=False)
        error = required_material_error(messages, [message])
        assert 'archive temporarily unavailable' in error
        assert '未能定位' not in error
    finally:
        resolver.close()

import pytest
from backend.core.messaging.wechat_content import attachment_kind, required_material_error, MessageContentResolver


@pytest.mark.parametrize('subtype,kind', [(6, 'file'), (19, 'merged_forward')])
@pytest.mark.parametrize('body', ['<msg><appmsg>truncated', '<msg><appmsg/></msg>'])
def test_declared_file_type_cannot_bypass_gate_when_xml_is_broken(subtype, kind, body):
    message = {'message_type': (subtype << 32) | 49, 'text': body}
    assert attachment_kind(message) == kind
    assert required_material_error([message], [])


def test_declared_quote_with_missing_body_blocks_without_guessing_reference():
    resolver = MessageContentResolver(clock=lambda: 100,
        quote_reader=lambda *a: pytest.fail('there is no valid reference id'))
    message = {'local_id': 1, 'message_type': (57 << 32) | 49, 'timestamp': 100, 'text': 'broken quote body'}
    try:
        enriched = resolver.enrich([message], 'bot', 'room', private=False)
        assert '原消息 ID' in required_material_error(enriched, [message])
        assert not resolver.quote_jobs
    finally:
        resolver.close()

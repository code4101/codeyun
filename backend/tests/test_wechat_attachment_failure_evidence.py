from backend.core.messaging.wechat_direct import attachments
import pytest


@pytest.mark.parametrize('committed,expected,calls', [(None, 'uncertain', 1), (False, 'failed', 2)])
def test_explicit_negative_receipt_never_becomes_sent(committed, expected, calls):
    from unittest.mock import Mock
    receipt = {'ok': False, 'verified': False, 'committed': committed, 'reason': 'not confirmed'}
    sender = Mock(return_value=receipt)
    result = attachments.send_one({'chat_id': 'room', 'account_id': 'bot'},
        {'kind': 'file', 'path': 'file'}, attachment_sender=sender, verify=lambda *a: None,
        stop_event=None, wait=lambda *a: False, max_retries=1)
    assert result['status'] == expected and sender.call_count == calls
    assert all(entry['receipt'] == receipt for entry in result['attempts'])


def test_negative_receipt_can_only_be_confirmed_by_archive_evidence():
    result = attachments.send_one({'chat_id': 'room', 'account_id': 'bot'},
        {'kind': 'file', 'path': 'file'}, attachment_sender=lambda *a, **kw: {'verified': False},
        verify=lambda *a: 'sent', stop_event=None, wait=lambda *a: False)
    assert result['status'] == 'sent' and result['receipt'] == {'readback': 'confirmed'}


@pytest.mark.parametrize('title', ['a&amp;b.txt', '<![CDATA[a&b.txt]]>'])
@pytest.mark.parametrize('digest', ['', '<md5>' + 'AB' * 16 + '</md5>'])
def test_file_echo_decodes_titles_and_accepts_normalized_digest(title, digest):
    xml = f'<msg><appmsg><type>6</type><title>{title}</title><appattach><totallen> 123 </totallen></appattach>{digest}</appmsg></msg>'
    assert attachments.file_echo_matches(xml, name='a&b.txt', size=123, md5='ab' * 16)


@pytest.mark.parametrize('digest', ['CD' * 16, 'invalid', 'ab' * 15])
def test_file_echo_present_wrong_digest_cannot_prove_delivery(digest):
    xml = f'<msg><appmsg><type>6</type><title>a.txt</title><appattach><totallen>123</totallen><md5>{digest}</md5></appattach></appmsg></msg>'
    assert not attachments.file_echo_matches(xml, name='a.txt', size=123, md5='ab' * 16)


def test_file_echo_needs_a_valid_file_card_with_matching_name_and_size():
    xml = '<msg><appmsg><type>6</type><title>a.txt</title><appattach><totallen>123</totallen></appattach></appmsg></msg>'
    for body, name, size in [(xml, 'other.txt', 123), (xml, 'a.txt', 124),
                             (xml.replace('<type>6', '<type>5'), 'a.txt', 123),
                             ('<broken>', 'a.txt', 123)]:
        assert not attachments.file_echo_matches(body, name=name, size=size, md5='ab' * 16)


def test_delivery_digest_handles_empty_and_multiple_chunks_with_bounded_reads(tmp_path, monkeypatch):
    import hashlib
    from pathlib import Path
    original_open = Path.open
    payload = b'wechat-original\x00' * 180000
    path = tmp_path / 'original.bin'
    path.write_bytes(payload)
    class BoundedReader:
        def __enter__(self):
            self.stream = original_open(path, 'rb')
            return self
        def __exit__(self, *args):
            self.stream.close()
        def read(self, size=-1):
            assert 0 < size <= 1024 * 1024, 'verification must not load the whole file'
            return self.stream.read(size)
    monkeypatch.setattr(Path, 'open', lambda *args, **kwargs: BoundedReader())
    assert attachments.file_digest(path) == (len(payload), hashlib.md5(payload).hexdigest())
    with original_open(path, 'wb'):
        pass
    assert attachments.file_digest(path) == (0, hashlib.md5(b'').hexdigest())


def test_attachment_retry_retains_each_native_failure_snapshot():
    failures = []
    def sender(*args, **kwargs):
        error = RuntimeError('native input failed')
        error.committed = False
        error.diagnostics = {'reason': 'target_window_closed', 'observed_at': len(failures)}
        failures.append(error)
        raise error
    outcome = attachments.send_one({'chat_id': 'c', 'account_id': 'a'},
        {'path': 'file', 'kind': 'file'}, attachment_sender=sender,
        verify=lambda *args: None, stop_event=None, wait=lambda *args: False, max_retries=1)
    assert outcome['status'] == 'failed'
    assert [a['diagnostics']['observed_at'] for a in outcome['attempts']] == [0, 1]


def test_readback_exception_does_not_abort_remaining_batch_or_resend():
    class Store:
        def __init__(self):
            self.results = []
        def begin_send(self, *args, **kwargs):
            return len(self.results) + 1
        def finish_send(self, send_id, status, result):
            self.results.append((send_id, status, result))
    store, calls, notices = Store(), [], []
    def sender(chat, path, **kwargs):
        calls.append(path)
        if path == 'first':
            raise RuntimeError('commit status unknown')
        return {'verified': True}
    def verify(*args):
        raise OSError('archive temporarily inaccessible')
    items = [{'path': path, 'kind': 'file', 'error': None} for path in ('first', 'second')]
    statuses = attachments.deliver(store, 'key', {'chat_id': 'c', 'account_id': 'a'}, items,
        turn_id=1, attachment_sender=sender, verify=verify, notify=notices.append,
        wait=lambda *args: False)
    assert statuses == ['uncertain', 'sent']
    assert calls == ['first', 'second']
    first = store.results[0][2]
    assert len(first['attempts']) == 1
    assert len(first['attempts'][0]['readback_errors']) == 2
    assert len(notices) == 1 and '送达未确认' in notices[0]

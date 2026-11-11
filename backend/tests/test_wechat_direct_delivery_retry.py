"""直连附件发送：确定没发出才重试；不确定先回读；判断不了不重发；最终失败合并提示一次。"""
from backend.core.messaging.wechat_direct import attachments
from backend.core.messaging.wechat_direct.store import DirectStore

CHAT = {'key': 'direct-1', 'chat_id': '1@chatroom', 'account_id': 'wxid_bot01'}


def test_cancelled_batch_finishes_records_without_sending_or_notice(tmp_path):
    import threading
    stop = threading.Event()
    stop.set()
    store = DirectStore(tmp_path / 'direct.sqlite')
    sender, verify, notices = Sender(), Verify(), []
    items = [{'kind': 'file', 'path': str(tmp_path / name), 'error': None} for name in ('a.txt', 'b.txt')]
    ids = [store.begin_send(CHAT['key'], item['path'], kind='file', turn_id=1) for item in items]
    statuses = attachments.deliver(store, CHAT['key'], CHAT, items, turn_id=1, send_ids=ids,
        attachment_sender=sender, verify=verify, notify=notices.append, stop_event=stop)
    assert statuses == ['failed', 'failed']
    assert sender.calls == [] and notices == [] and verify.calls == 0
    rows = store.sends(1)
    assert len(rows) == 2 and all(row['status'] == 'failed' for row in rows)


def test_cancel_after_first_submission_does_not_send_remaining_batch(tmp_path):
    import threading
    stop, calls = threading.Event(), []

    def sender(*args, **kwargs):
        calls.append(args)
        stop.set()
        return {'verified': True}

    items = [{'kind': 'file', 'path': str(tmp_path / name), 'error': None} for name in ('a.txt', 'b.txt')]
    store = DirectStore(tmp_path / 'direct.sqlite')
    statuses = attachments.deliver(store, CHAT['key'], CHAT, items, turn_id=None,
        attachment_sender=sender, stop_event=stop)
    assert statuses == ['sent', 'failed'] and len(calls) == 1


def err(message='boom', committed=None, cls=RuntimeError):
    exc = cls(message)
    if committed is not None or cls is TimeoutError:
        exc.committed = committed
    return exc


class Sender:
    def __init__(self, *outcomes):
        self.outcomes, self.calls = list(outcomes), []

    def __call__(self, recipient, path, *, sender_account_id, kind, stop_event=None):
        self.calls.append((kind, path))
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class Verify:
    def __init__(self, *verdicts):
        self.verdicts, self.calls = list(verdicts), 0

    def __call__(self, chat, item, since):
        self.calls += 1
        return self.verdicts.pop(0) if self.verdicts else None


def run(tmp_path, sender, verify, items=None):
    store = DirectStore(tmp_path / 'direct.sqlite')
    waits, notices = [], []
    items = items or [{'kind': 'image', 'path': str(tmp_path / 'a.png'), 'error': None}]
    statuses = attachments.deliver(store, CHAT['key'], CHAT, items, turn_id=None, attachment_sender=sender,
                                   verify=verify, notify=notices.append, wait=lambda stop, s: waits.append(s) or False)
    return statuses, store, waits, notices


def test_definitely_not_sent_retries_every_30s_then_succeeds(tmp_path):
    sender = Sender(err('resource_busy', committed=False), err('草稿', committed=False), {'verified': True})
    verify = Verify()
    statuses, store, waits, notices = run(tmp_path, sender, verify)
    assert statuses == ['sent'] and len(sender.calls) == 3 and waits == [30, 30]
    assert verify.calls == 0 and notices == []  # 确定没发出不需要回读


def test_definitely_not_sent_gives_up_after_three_retries(tmp_path):
    sender = Sender(*[err('LeaseError resource_busy', committed=False) for _ in range(4)])
    statuses, store, waits, notices = run(tmp_path, sender, Verify())
    assert statuses == ['failed'] and len(sender.calls) == 4 and waits == [30, 30, 30]  # 最多共 4 次
    assert notices == ['图片 a.png 没发出去：桌面正被其他任务占用']


def test_uncertain_but_readback_confirms_sent_is_never_resent(tmp_path):
    sender = Sender(err('SceneNotFound after click', committed=True))
    statuses, store, waits, notices = run(tmp_path, sender, Verify('sent'))
    assert statuses == ['sent'] and len(sender.calls) == 1 and notices == []
    assert waits == []


def test_committed_send_is_not_retried_even_when_readback_absent_twice(tmp_path):
    sender = Sender(err('timeout after click', committed=True), {'verified': True})
    verify = Verify('absent', 'absent')
    statuses, store, waits, notices = run(tmp_path, sender, verify)
    assert statuses == ['uncertain'] and len(sender.calls) == 1 and verify.calls == 2
    assert waits == [30]


def test_uncertain_absent_then_unknown_is_not_resent(tmp_path):
    sender = Sender(err('timeout', committed=True))
    statuses, store, waits, notices = run(tmp_path, sender, Verify('absent', None))
    assert statuses == ['uncertain'] and len(sender.calls) == 1


def test_readback_unavailable_never_resends_and_notifies_once(tmp_path):
    sender = Sender(err('unknown', committed=None, cls=TimeoutError))
    verify = Verify(None, None)
    statuses, store, waits, notices = run(tmp_path, sender, verify)
    assert statuses == ['uncertain'] and len(sender.calls) == 1 and verify.calls == 2 and waits == [30]
    assert notices == ['图片 a.png 送达未确认：没能确认是否已发出，为避免重复没有重发']


def test_unknown_stage_exception_is_treated_as_uncertain(tmp_path):
    sender = Sender(RuntimeError('no committed attribute'))
    statuses, *_ = run(tmp_path, sender, Verify(None, None))
    assert statuses == ['uncertain'] and len(sender.calls) == 1  # 无法判断一律按不确定，不盲目重发


def test_unknown_commit_is_not_retried_on_missing_archive(tmp_path):
    sender = Sender(err(committed=None))
    statuses, *_ = run(tmp_path, sender, Verify('absent', 'absent'))
    assert statuses == ['uncertain'] and len(sender.calls) == 1


def test_gif_echo_accepts_sticker_and_appmsg8_without_export(tmp_path):
    from types import SimpleNamespace
    path = tmp_path / 'laugh.gif'
    path.write_bytes(b'GIF89a-attachment')
    _, digest = attachments.file_digest(path)
    for body in [f'<msg><emoji md5="{digest}"/></msg>',
                 f'<msg><appmsg><type>8</type><appattach><emoticonmd5>{digest}</emoticonmd5></appattach></appmsg></msg>']:
        storage = SimpleNamespace(poll_updates=lambda: None,
            list_messages=lambda *a, **k: {'items': [{'sender_username': CHAT['account_id'], 'create_time': 1001,
                'local_id': 1, 'message_text': body}]},
            message_resources=lambda *a: (_ for _ in ()).throw(AssertionError('无需再次导出原件')))
        for kind in ['image', 'file']:
            assert attachments.echo_verdict(CHAT, {'kind': kind, 'path': str(path)}, 1000,
                storage_factory=lambda a: storage) == 'sent'


def test_false_attachment_failure_can_be_corrected_by_delivery_evidence(tmp_path):
    store = DirectStore(tmp_path / 'direct.sqlite')
    send = store.begin_send('k', 'laugh.gif', kind='file')
    store.finish_send(send, 'failed', {'committed': True})
    assert store.reconcile_send(send, sent=True, evidence='归档消息42的附件MD5与原件一致')['status'] == 'sent'
    assert '现已核验实际送达，不再补发' in store.delivery_context('k')


def test_two_failures_merge_into_one_notice(tmp_path):
    items = [{'kind': 'image', 'path': str(tmp_path / 'a.png'), 'error': None},
             {'kind': 'file', 'path': str(tmp_path / 'b.pdf'), 'error': None},
             {'kind': 'file', 'path': 'relative.txt', 'error': 'ValueError: 发送附件须使用绝对路径'}]
    sender = Sender(*[err('唯一可核验的聊天', committed=False) for _ in range(4)], {'ok': True})
    statuses, store, waits, notices = run(tmp_path, sender, Verify(), items=items)
    assert statuses == ['failed', 'sent', 'failed']
    assert notices == ['图片 a.png 没发出去：找不到要发送的聊天；文件 relative.txt 没发出去：文件路径无效']


def test_echo_verdict_matches_image_md5_and_file_name_size(tmp_path):
    image, doc = tmp_path / 'a.png', tmp_path / 'b.pdf'
    image.write_bytes(b'png-bytes')
    doc.write_bytes(b'%PDF-1.4 data')
    size, md5 = attachments.file_digest(image)

    class Storage:
        def __init__(self, rows):
            self.rows = rows

        def poll_updates(self):
            pass

        def list_messages(self, chat, limit, include_resources):
            return {'items': self.rows}

        def message_resources(self, chat, local_id):
            return {'items': []}
    since = 1000.0
    img_row = {'sender_username': CHAT['account_id'], 'create_time': 1001, 'local_type_normalized': 3, 'local_id': 1,
               'message_text': f'<msg><img md5="{md5}" length="{size}"/></msg>'}
    file_row = {'sender_username': CHAT['account_id'], 'create_time': 1001, 'local_type_normalized': 49, 'local_id': 2,
                'message_text': f'<msg><appmsg><type>6</type><title>b.pdf</title><appattach><totallen>{doc.stat().st_size}</totallen></appattach></appmsg></msg>'}
    old_row = {**img_row, 'create_time': 900}
    other_sender = {**img_row, 'sender_username': 'wxid_human'}
    verdict = lambda item, rows: attachments.echo_verdict(CHAT, item, since, storage_factory=lambda a: Storage(rows))
    image_item, file_item = {'kind': 'image', 'path': str(image)}, {'kind': 'file', 'path': str(doc)}
    assert verdict(image_item, [img_row]) == 'sent'
    upper_single_quote = {**img_row, 'message_text': f"<msg><img md5='{md5.upper()}'/></msg>"}
    assert verdict(image_item, [upper_single_quote]) == 'sent'
    thumb_only = {**img_row, 'message_text': f'<msg><img cdnthumbmd5="{md5}"/></msg>'}
    assert verdict(image_item, [thumb_only]) == 'absent'
    wrong_original = {**img_row, 'message_text': f'<msg><img md5="{"0" * 32}" cdnthumbmd5="{md5}"/></msg>'}
    assert verdict(image_item, [wrong_original]) == 'absent'
    assert verdict(file_item, [file_row]) == 'sent'
    assert verdict(image_item, [old_row, other_sender]) == 'absent'  # 发送开始之前的、别人发的都不算
    length_only = {**img_row, 'message_text': f'<msg><img md5="{"0" * 32}" length="{size}"/></msg>'}
    assert verdict(image_item, [length_only]) == 'absent'  # 实测 length 不等于原图字节数，只认 md5
    assert verdict(file_item, [{**file_row, 'message_text': '<title>b.pdf</title><totallen>1</totallen>'}]) == 'absent'

    def broken(account):
        raise RuntimeError('db locked')
    assert attachments.echo_verdict(CHAT, image_item, since, storage_factory=broken) is None  # 拿不到结果

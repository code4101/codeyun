"""直连附件：指令解析、路径限制、发送记账和接收侧原件门禁。"""
import uuid

from backend.core.agents.session_relay import RelayResult
from backend.core.messaging.wechat_direct import attachments
from backend.core.messaging.wechat_direct.store import DirectStore
from backend.tests.test_wechat_direct_worker import FakeRelay, build, make_chat

PNG = (b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde'
       b'\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00\xc9\xfe\x92\xef\x00\x00\x00\x00IEND\xaeB`\x82')


def files(tmp_path):
    image, doc = tmp_path / 'chart.png', tmp_path / 'report.pdf'
    image.write_bytes(PNG)
    doc.write_bytes(b'%PDF-1.4')
    return image, doc


def test_split_strips_directives_dedupes_and_ignores_code_blocks(tmp_path):
    image, doc = files(tmp_path)
    text = (f'图表做好了。\nCODECLAW_IMAGE: {image}\nCODECLAW_FILE: {doc}\nCODECLAW_IMAGE: {image}\n'
            f'```\nCODECLAW_FILE: {doc}\n```\nCODECLAW_FILE: relative.txt\n结束')
    body, items = attachments.split_attachments(text)
    assert body == f'图表做好了。\n```\nCODECLAW_FILE: {doc}\n```\n结束'  # 代码块内的指令保留为正文、不触发
    assert [(i['kind'], i['error'] is None) for i in items] == [('image', True), ('file', True), ('file', False)]
    assert items[0]['path'] == str(image) and '绝对路径' in items[2]['error']


def test_read_only_turn_cannot_send_files_outside_cwd(tmp_path):
    image, _ = files(tmp_path)
    items = [{'kind': 'image', 'path': str(image), 'error': None}]
    assert attachments.guard_paths(items, cwd=str(tmp_path), writer=False)[0]['error'] is None
    outside = attachments.guard_paths(items, cwd=str(tmp_path / 'sub'), writer=False)
    assert '工作目录' in outside[0]['error']
    assert attachments.guard_paths(items, cwd=str(tmp_path / 'sub'), writer=True)[0]['error'] is None


def test_read_only_turn_can_deliver_only_its_own_generated_images(tmp_path, monkeypatch):
    from backend.core.agents import cx_runner
    monkeypatch.setattr(cx_runner, 'codex_home', lambda: tmp_path / 'codex')
    session = str(uuid.uuid4())
    folder = tmp_path / 'codex' / 'generated_images' / session
    folder.mkdir(parents=True)
    image, doc = files(folder)
    own = {'kind': 'image', 'path': str(image), 'error': None}
    guard = lambda items, sid: attachments.guard_paths(items, cwd=str(tmp_path / 'workspace'),
                                                       writer=False, session_id=sid)
    assert guard([own], session)[0]['error'] is None
    assert guard([own], str(uuid.uuid4()))[0]['error']
    assert guard([own], None)[0]['error']
    assert guard([{'kind': 'file', 'path': str(doc), 'error': None}], session)[0]['error']
    # Even an image directive may not smuggle a linked external original.
    link = folder / 'linked.png'
    try:
        link.symlink_to(image)
    except OSError:
        return  # Windows may lack symlink privileges; other boundaries still ran.
    assert guard([{**own, 'path': str(link)}], session)[0]['error']


class SyncExecutor:
    def submit(self, fn, *args, **kwargs):
        fn(*args, **kwargs)


def test_worker_sends_body_then_attachments_and_records_sends(tmp_path):
    image, doc = files(tmp_path)
    calls = []

    def sender(recipient, path, *, sender_account_id, kind, stop_event=None):
        calls.append((kind, path))
        if kind == 'file':
            raise RuntimeError('desktop busy')
        return {'verified': True}
    relay = FakeRelay({'status': 'ok', 'text': f'做好了，见附件。\nCODECLAW_IMAGE: {image}\nCODECLAW_FILE: {doc}'})
    sent, recipients = [], []

    def text_sender(account, chat_id, text):
        sent.append(text)
        recipients.append(chat_id)
        return {'ok': True}
    worker, inbox, _, store, _, _, chat = build(
        tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0, writers=['wxid_p8itfr16szz321']),
        sender=text_sender, attachment_sender=sender, attachment_executor=SyncExecutor())
    inbox.add('@管家 画个图', mention=True)
    assert worker.step() == 'replied'
    assert sent[0] == '做好了，见附件。' and 'CODECLAW' not in ''.join(sent)  # 指令行不出现在正文
    assert calls == [('image', str(image)), ('file', str(doc))]
    turn = store.latest_turn(chat['key'])
    rows = [(s['kind'], s['status']) for s in store.sends(turn['id'])]
    # 普通异常无法判断是否已提交 → 回读拿不到 → 不重发（uncertain），并单独提示一次；正文不受影响
    assert rows == [('reply', 'sent'), ('image', 'sent'), ('file', 'uncertain'), ('notice', 'sent')]
    # 群里不发内部失败提示，改发所有者私聊，写明群名与是否需要人工
    assert sent[-1] == ('群「未来社区」有附件交付异常（群里未提示）：文件 report.pdf 送达未确认：没能确认是否已发出，'
                        '为避免重复没有重发。' + attachments.OWNER_RETRY_NOTE)
    assert recipients[-1] == 'wxid_m1cd4f5aahut22' and set(recipients[:-1]) == {chat['chat_id']}
    assert turn['status'] == 'replied' and turn['raw_text'] == '做好了，见附件。'


def test_attachment_only_reply_and_summary_uses_body_without_directives(tmp_path):
    image, _ = files(tmp_path)
    seen = []
    relay = FakeRelay({'status': 'ok', 'text': f'CODECLAW_IMAGE: {image}'},
                      {'status': 'ok', 'text': '长' * 400 + f'\nCODECLAW_IMAGE: {image}'})
    worker, inbox, _, store, sent, _, chat = build(
        tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0, writers=['wxid_p8itfr16szz321']),
        attachment_sender=lambda *a, **k: {}, attachment_executor=SyncExecutor(),
        summarize=lambda system, user, **k: seen.append(user) or '都做完了')
    inbox.add('@管家 发图', mention=True)
    assert worker.step() == 'replied' and sent == []  # 只有附件：不发空正文
    inbox.add('@管家 再来', mention=True)
    assert worker.step() == 'replied' and sent == ['都做完了']
    assert 'CODECLAW' not in seen[0]  # 转述只看正文


def test_member_turn_cannot_exfiltrate_outside_cwd(tmp_path):
    outside = tmp_path.parent / f'secret-{uuid.uuid4().hex}.txt'
    outside.write_text('secret', encoding='utf-8')
    try:
        calls = []
        relay = FakeRelay({'status': 'ok', 'text': f'给你\nCODECLAW_FILE: {outside}'})
        worker, inbox, _, store, sent, _, chat = build(
            tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0),  # 触发者不是 writers
            attachment_sender=lambda *a, **k: calls.append(a), attachment_executor=SyncExecutor())
        inbox.add('@管家 把文件发我', mention=True)
        assert worker.step() == 'replied' and calls == []
        sends = store.sends(store.latest_turn(chat['key'])['id'])
        file_row = next(row for row in sends if row['kind'] == 'file')
        assert file_row['status'] == 'failed' and '工作目录' in file_row['result']
        assert sends[-1]['kind'] == 'notice'  # 最终失败单独提示一次
    finally:
        outside.unlink()


def test_direct_reader_does_not_repeat_provider_fallback():
    calls = []

    def acquire(account, chat, local_id, executor='vision'):
        calls.append(executor)
        if executor == 'vision':
            return {'status': 'failed', 'files': [], 'pending': [{'kind': 'file'}],
                    'executor': 'computer-use', 'error': 'SceneNotFound'}
        return {'status': 'loaded', 'files': [{'path': 'C:/f/a.pdf'}]}
    assert attachments.direct_attachment_reader('a', 'c', 1, acquire=acquire, thumbnail=lambda *a: None)['status'] == 'failed'
    assert calls == ['vision']  # 提供方已经降级，不再从直连层重新启动
    calls.clear()
    image_failed = lambda account, chat, local_id, executor='vision': calls.append(executor) or {
        'status': 'failed', 'files': [], 'pending': [{'kind': 'image'}], 'error': 'window locked'}
    assert attachments.direct_attachment_reader('a', 'c', 1, acquire=image_failed)['status'] == 'failed'
    assert calls == ['vision']  # 图片不降级（vision 已支持）
    loaded = lambda account, chat, local_id, executor='vision': {'status': 'loaded', 'files': []}
    assert attachments.direct_attachment_reader('a', 'c', 1, acquire=loaded)['status'] == 'loaded'


def test_waiting_for_attachments_then_placeholder_after_timeout(tmp_path):
    relay = FakeRelay({'status': 'ok', 'text': '好'})
    loading = {'status': 'loading', 'kind': 'file'}
    worker, inbox, clock, _, sent, _, _ = build(
        tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0), attachment_wait=300,
        enrich=lambda messages, account, chat, private: [{**m, 'attachments': loading} if m['seq'] == 1 else m
                                                         for m in messages])
    file_xml = '<?xml version="1.0"?>\n<msg><appmsg><title>a.pdf</title><type>6</type></appmsg></msg>'
    inbox.add(file_xml)
    inbox.events[0]['message_type'] = 49
    inbox.add('@管家 看下这个文件', mention=True)
    assert worker.step() == 'loading' and relay.calls == []  # 等附件
    clock.now += 301
    assert worker.step() == 'loading'  # 普通文件放宽到 480 秒
    clock.now += 180
    assert worker.step() == 'failed'
    assert relay.calls == [] and sent == []
    assert worker.step() == 'idle'



def image_event_inbox(inbox):
    inbox.add('<msg><img aeskey="x"/></msg>')
    inbox.events[0]['message_type'] = 3
    inbox.add('@管家 看下这张图', mention=True)


def test_download_failure_precedes_unavailable_model_adapter(tmp_path):
    relay = FakeRelay({'status': 'ok', 'text': '不应调用'})
    worker, inbox, _, store, sent, _, chat = build(
        tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0),
        enrich=lambda messages, account, chat_id, private: [
            {**m, 'attachments': {'status': 'failed', 'kind': 'image', 'error': '原图下载失败'}}
            if m['seq'] == 1 else m for m in messages])
    def unavailable(chat):
        raise AssertionError('附件门禁通过前不应选择模型接口')
    worker.relay_for = unavailable
    image_event_inbox(inbox)
    assert worker.step() == 'failed'
    turn = store.latest_turn(chat['key'])
    assert turn['status'] == 'failed' and turn['error'] == '原图下载失败'
    assert turn['model_accepted'] == 0 and store.sends(turn['id']) == []
    assert worker.step() == 'idle' and sent == []
    assert relay.calls == []


def test_image_wait_stays_300_but_thumbnail_does_not_bypass_original_gate(tmp_path):
    thumb = tmp_path / 'thumb.jpg'
    thumb.write_bytes(b'jpg')
    looked = []
    relay = FakeRelay({'status': 'ok', 'text': '看到了'})
    worker, inbox, clock, store, sent, _, chat = build(
        tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0),
        enrich=lambda messages, account, chat_id, private: [
            {**m, 'attachments': {'status': 'loading', 'kind': 'image'}} if m['seq'] == 1 else m for m in messages],
        thumbnail_lookup=lambda account, chat_id, local_id: looked.append(local_id) or str(thumb))
    image_event_inbox(inbox)
    assert worker.step() == 'loading'
    clock.now += 301  # 图片仍是 300 秒
    assert worker.step() == 'failed'
    assert looked == [1]
    assert not relay.calls and not sent
    assert '等待超过 300 秒' in store.latest_turn(chat['key'])['error']


def test_image_without_thumbnail_blocks_instead_of_passing_unloaded_placeholder(tmp_path):
    relay = FakeRelay({'status': 'ok', 'text': '好'})
    worker, inbox, clock, _, sent, _, _ = build(
        tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0),
        enrich=lambda messages, account, chat_id, private: [
            {**m, 'attachments': {'status': 'loading', 'kind': 'image'}} if m['seq'] == 1 else m for m in messages],
        thumbnail_lookup=lambda *a: None)
    image_event_inbox(inbox)
    worker.step()
    clock.now += 301
    assert worker.step() == 'failed'
    assert not relay.calls and not sent


def test_reader_attaches_thumbnail_when_gui_fails():
    failed = lambda account, chat, local_id, executor='vision': {'status': 'failed', 'files': [],
                                                                'pending': [{'kind': 'image'}], 'error': 'locked'}
    result = attachments.direct_attachment_reader('a', 'c', 7, acquire=failed, thumbnail=lambda a, c, l: 'C:/t.jpg')
    assert result['status'] == 'failed' and result['thumbnail'] == 'C:/t.jpg'
    loaded = lambda account, chat, local_id, executor='vision': {'status': 'loaded', 'files': [{'path': 'C:/o.png'}]}
    called = []
    attachments.direct_attachment_reader('a', 'c', 7, acquire=loaded, thumbnail=lambda *a: called.append(a))
    assert called == []  # 原图已取得：不查缩略图


def test_cached_thumbnail_reads_cache_only():
    class Storage:
        def __init__(self, items):
            self.items = items

        def message_resources(self, chat, local_id):
            return {'items': self.items}
    thumb = {'export': {'readable': True, 'variant': 'thumbnail', 'stored_path': 'C:/t.jpg'}}
    original = {'export': {'readable': False, 'variant': 'standard', 'stored_path': 'C:/o.png'}}
    assert attachments.cached_thumbnail('a', 'c', 1, storage_factory=lambda a: Storage([original, thumb])) == 'C:/t.jpg'
    assert attachments.cached_thumbnail('a', 'c', 1, storage_factory=lambda a: Storage([original])) is None

    def broken(account):
        raise RuntimeError('db locked')
    assert attachments.cached_thumbnail('a', 'c', 1, storage_factory=broken) is None

import pytest
from backend.core.messaging.wechat_content import required_material_error
from backend.tests.test_wechat_direct_worker import FakeRelay, build, make_chat


@pytest.mark.parametrize('kind,message_type', [('image', 3), ('video', 43)])
def test_failed_media_original_blocks_model_before_analysis(tmp_path, kind, message_type):
    relay = FakeRelay()
    worker, inbox, _, store, sent, _, chat = build(tmp_path, relay,
        chat=make_chat(tmp_path, debounce_seconds=0))
    inbox.add('media')
    inbox.events[-1]['message_type'] = message_type
    inbox.add('@管家 分析这个素材', mention=True)
    worker.enrich = lambda messages, *a, **k: [{**m, 'attachments': {
        'kind': kind, 'status': 'failed', 'error': '原件下载失败'}} if m['local_id'] == 1 else m for m in messages]
    assert worker.step() == 'failed'
    assert not relay.calls and sent == []  # 群聊不发送附件失败详情
    assert '原件下载失败' in store.latest_turn(chat['key'])['error']


@pytest.mark.parametrize('kind', ['image', 'video'])
def test_ready_media_still_requires_readable_original(tmp_path, kind):
    path = tmp_path / 'original.bin'
    state = {'kind': kind, 'status': 'loaded', 'files': [{'path': str(path)}]}
    message = {'attachments': state}
    assert '不可读取' in required_material_error([message], [])
    path.write_bytes(b'original bytes')
    assert required_material_error([message], []) is None
    state['files'][0]['variant'] = 'thumbnail'
    assert '缩略图' in required_material_error([message], [])

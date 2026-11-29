import threading
import pytest

from backend.core.messaging.wechat_content import MessageContentResolver, attachments_loading, required_material_error
from backend.core.messaging.wechat_direct.compose import render_event


@pytest.mark.parametrize('failure, expected', [
    (ValueError('引用链缺少中间消息'), '引用链缺少中间消息'),
    (OSError('archive unavailable'), '引用原消息读取失败：OSError: archive unavailable'),
    (None, '归档中未能定位被引用的原消息'),
])
def test_quote_resolution_failure_remains_a_material_gate(failure, expected):
    """A failed quote lookup must not turn into an ordinary text-only question."""
    def read(*identity):
        if failure is not None:
            raise failure
        return None
    resolver = MessageContentResolver(clock=lambda: 100, quote_reader=read)
    question = {'local_id': 10, 'timestamp': 100, 'message_type': 49,
                'text': '<msg><appmsg><type>57</type><title>分析引用文件</title>'
                        '<refermsg><svrid>123</svrid></refermsg></appmsg></msg>'}
    try:
        resolver.enrich([question], 'bot', 'room', private=False)
        future = next(iter(resolver.quote_jobs.values()))
        if failure is None:
            future.result(timeout=3)
        else:
            with pytest.raises(type(failure)):
                future.result(timeout=3)
        ready = resolver.enrich([question], 'bot', 'room', private=False)
        assert not attachments_loading(ready)
        assert required_material_error(ready, ready) == expected
        assert ready[0]['quoted_source']['attachments']['status'] == 'failed'
        assert not resolver.attachment_jobs  # No invented original identity or GUI download.
    finally:
        resolver.close()


def test_loaded_batch_needs_each_original_identity_not_just_one_readable_file(tmp_path):
    path = tmp_path / 'one.txt'
    path.write_text('original', encoding='utf-8')
    state = {'status': 'loaded', 'kind': 'merged_forward', 'required_resources': [
        {'data_index': 1, 'kind': 'file'}, {'data_index': 2, 'kind': 'image'}],
        'files': [{'data_index': '1', 'kind': 'file', 'path': str(path)}]}
    message = {'attachments': state}
    assert '清单不完整：2' in required_material_error([message], [])
    state['files'].append({'data_index': '2', 'kind': 'file', 'path': str(path)})
    assert required_material_error([message], [])  # Wrong kind cannot satisfy the image.
    state['files'][-1]['kind'] = 'image'
    assert required_material_error([message], []) is None
    state['pending'] = [{'data_index': 3}]
    assert '未完成' in required_material_error([message], [])


def test_preflight_detects_truncated_and_same_size_replaced_original(tmp_path):
    import hashlib
    path = tmp_path / 'original.html'
    original = b'<html>original</html>'
    path.write_bytes(original)
    message = {'message_type': 49, 'text': '<msg><appmsg><type>6</type></appmsg></msg>',
        'attachments': {'kind': 'file', 'status': 'loaded', 'files': [{'path': str(path),
            'size': len(original), 'md5': hashlib.md5(original).hexdigest()}]}}
    assert required_material_error([message], []) is None
    path.write_bytes(b'partial')
    assert '变化' in required_material_error([message], [])
    path.write_bytes(b'x' * len(original))
    assert '变化' in required_material_error([message], [])
    message['attachments']['files'][0].pop('md5')
    path.write_bytes(b'partial')
    assert '大小不符' in required_material_error([message], [])


def test_attachment_reader_preserves_readback_failure_without_losing_first_gui_error(monkeypatch):
    from backend.core.messaging.wechat_content import acquire_attachments
    from backend.core.messaging import wechat_resource_acquisition
    errors = [{'phase': 'archive_refresh', 'error': 'refresh unavailable'}]
    result = {'pending': [{'data_index': '0', 'kind': 'file'}], 'resources': {'items': []},
              'readback_errors': errors, 'gui': {'error': 'cannot activate',
                                              'diagnostics': {'reason': 'foreground_refused'}}}
    monkeypatch.setattr(wechat_resource_acquisition, 'acquire_message_resources', lambda *a, **kw: result)
    failure = acquire_attachments('account', 'chat', 5)
    assert failure['status'] == 'failed' and 'cannot activate' in failure['error']
    assert failure['diagnostics']['reason'] == 'foreground_refused'
    assert failure['readback_errors'] == errors
    result['gui'] = {}
    assert acquire_attachments('account', 'chat', 5)['error'] == 'refresh unavailable'


def test_attachment_reader_requires_a_complete_provider_receipt(monkeypatch):
    from backend.core.messaging import wechat_content as content, wechat_resource_acquisition as provider

    result = {'complete': False, 'pending': [], 'resources': {'items': [{'data_index': '0', 'export': {
        'kind': 'image', 'readable': True, 'variant': 'standard', 'stored_path': 'C:/original.jpg'}}]},
        'gui': {'error': 'GUI 未完成'}, 'transport': 'vision'}
    monkeypatch.setattr(provider, 'acquire_message_resources', lambda *a, **k: result)
    assert content.acquire_attachments('bot', 'room', 5)['status'] == 'failed'
    result['complete'] = True
    assert content.acquire_attachments('bot', 'room', 5)['status'] == 'loaded'


def test_attachment_failure_retains_original_gui_evidence(monkeypatch):
    from backend.core.messaging import wechat_content as content, wechat_resource_acquisition as provider
    evidence = {'reason': 'different_input_desktop', 'input_desktop': 'Winlogon', 'thread_desktop': 'Default'}
    monkeypatch.setattr(provider, 'acquire_message_resources', lambda *a, **k: {
        'pending': [{'data_index': 1}], 'resources': {'items': []}, 'transport': 'vision',
        'gui': {'error': 'x' * 500, 'diagnostics': evidence}})
    result = content.acquire_attachments('bot', 'room', 42)
    assert result['diagnostics'] == evidence
    assert result['error'].startswith('[different_input_desktop]') and len(result['error']) == 300
    message = {'message_type': 49, 'text': '<msg><appmsg><type>6</type></appmsg></msg>',
               'attachments': {**result, 'kind': 'file'}}
    assert required_material_error([message], [message]).startswith('[different_input_desktop]')


def test_attachment_exception_retains_failure_time_snapshot(monkeypatch):
    from backend.core.messaging import wechat_content as content, wechat_resource_acquisition as provider
    error = RuntimeError('activation failed')
    error.diagnostics = {'reason': 'target_window_closed', 'target_exists': False}
    def fail(*a, **k):
        raise error
    monkeypatch.setattr(provider, 'acquire_message_resources', fail)
    result = content.acquire_attachments('bot', 'room', 42)
    assert result['diagnostics'] == error.diagnostics
    assert result['error'].startswith('[target_window_closed]')


def test_async_attachment_reader_exception_keeps_original_diagnostics():
    evidence = {'reason': 'different_input_desktop', 'observed_at': 123,
                'input_desktop': 'Winlogon', 'thread_desktop': 'Default'}
    error = RuntimeError('x' * 500)
    error.diagnostics = evidence
    def reader(*identity):
        raise error
    message = {'local_id': 42, 'timestamp': 100, 'message_type': 49,
               'text': '<msg><appmsg><type>6</type><title>a.txt</title></appmsg></msg>'}
    resolver = MessageContentResolver(clock=lambda: 100, attachment_reader=reader)
    try:
        resolver.attach([message], 'bot', 'room')
        resolver.attachment_jobs[('bot', 'room', 42)][0].result(timeout=3)
        result = resolver.attach([message], 'bot', 'room')[0]['attachments']
        assert result['diagnostics'] == evidence
        assert result['error'].startswith('[different_input_desktop]')
        assert len(result['error']) == 300
        assert required_material_error([{**message, 'attachments': result}], [message]).startswith(
            '[different_input_desktop]')
    finally:
        resolver.close()


def test_received_video_loads_once_through_shared_attachment_pipeline():
    calls, release = [], threading.Event()
    message = {'local_id': 42, 'timestamp': 100, 'message_type': '43',
               'text': '<msg><videomsg md5="abc"/></msg>'}

    def load(*identity):
        calls.append(identity)
        assert release.wait(3)
        return {'status': 'loaded', 'files': [{'kind': 'video', 'path': 'clip.mp4'}]}

    resolver = MessageContentResolver(clock=lambda: 100, attachment_reader=load)
    try:
        first = resolver.enrich([message], 'bot', 'room', private=False)
        assert attachments_loading(first)
        assert first[0]['attachments']['kind'] == 'video'
        release.set()
        next(iter(resolver.attachment_jobs.values()))[0].result(timeout=3)
        for _ in range(2):
            result = resolver.enrich([message], 'bot', 'room', private=False)
            assert result[0]['attachments']['status'] == 'loaded'
            assert result[0]['attachments']['files'][0]['path'] == 'clip.mp4'
            images = []
            assert render_event(result[0], images) == '[视频：已存到 clip.mp4]'
            assert images == []  # 视频通过本地路径读取，不冒充图片输入
        assert calls == [('bot', 'room', 42)]
    finally:
        release.set()
        resolver.close()


def test_quote_blocks_partial_forward_and_excludes_its_images():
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
        assert images == []
        assert '另一个附件未下载' in required_material_error(enriched, [reply])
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


def test_quote_of_robot_reply_recovers_task_file_and_new_request_retries_failure():
    calls = []
    file = {'local_id': 5, 'timestamp': 1, 'message_type': 49,
            'text': '<msg><appmsg><type>6</type><title>game.html</title></appmsg></msg>'}
    source = {'local_id': 8, 'timestamp': 100, 'message_type': 1, 'text': '之前的回复',
              'related_sources': [file]}
    reply = {'local_id': 10, 'timestamp': 100, 'message_type': 49,
             'text': '<msg><appmsg><type>57</type><title>请读文件</title>'
                     '<refermsg><type>1</type><svrid>123</svrid></refermsg></appmsg></msg>'}
    def load(*identity):
        calls.append(identity)
        return ({'status': 'failed', 'error': '桌面暂不可用'} if len(calls) == 1 else
                {'status': 'loaded', 'files': [{'path': 'game.html'}]})
    resolver = MessageContentResolver(clock=lambda: 100, attachment_reader=load,
                                      quote_reader=lambda *_: source)
    try:
        def enrich(message):
            return resolver.enrich([message], 'bot', 'room', private=False)
        enrich(reply)
        next(iter(resolver.quote_jobs.values())).result(timeout=3)
        enrich(reply)
        next(iter(resolver.attachment_jobs.values()))[0].result(timeout=3)
        failed = enrich(reply)[0]['quoted_source']['related_sources'][0]['attachments']
        assert failed['error'] == '桌面暂不可用'
        assert len(calls) == 1
        later = {**reply, 'local_id': 11}
        enrich(later)
        list(resolver.quote_jobs.values())[-1].result(timeout=3)
        enrich(later)
        next(iter(resolver.attachment_jobs.values()))[0].result(timeout=3)
        ready = enrich(later)
        assert not attachments_loading(ready)
        assert 'game.html' in render_event(ready[0], [])
        assert len(calls) == 2  # 新请求一次；重复轮询不反复触发下载。
    finally:
        resolver.close()


def test_manual_attempt_retries_failed_direct_and_quoted_files_without_reload():
    file = {'local_id': 5, 'timestamp': 100, 'message_type': 49,
            'text': '<msg><appmsg><type>6</type></appmsg></msg>'}
    quoted = {'local_id': 10, 'timestamp': 100, 'message_type': 49,
              'text': '<msg><appmsg><type>57</type><refermsg><svrid>123</svrid>'
                      '</refermsg></appmsg></msg>'}
    for message in (file, quoted):
        calls = []
        def load(*identity):
            calls.append(identity)
            return {'status': 'failed', 'error': '暂时不可用'}
        resolver = MessageContentResolver(clock=lambda: 100, attachment_reader=load,
                                          quote_reader=lambda *_: file)
        try:
            def prepare(attempt):
                enriched = resolver.enrich([{**message, '_manual_reply_attempt': attempt}],
                                           'bot', 'room', private=False)
                for future in resolver.quote_jobs.values():
                    future.result(timeout=3)
                resolver.enrich([{**message, '_manual_reply_attempt': attempt}], 'bot', 'room', private=False)
                for future, _ in resolver.attachment_jobs.values():
                    future.result(timeout=3)
                return enriched
            prepare('first')
            prepare('first')
            assert len(calls) == 1
            prepare('second')
            prepare('second')
            assert len(calls) == 2
        finally:
            resolver.close()


def test_two_quotes_do_not_alternate_failed_retries_forever():
    file = {'local_id': 5, 'timestamp': 100, 'message_type': 49,
            'text': '<msg><appmsg><type>6</type></appmsg></msg>'}
    resolver = MessageContentResolver(clock=lambda: 100, attachment_reader=lambda *_: {'status': 'failed'})
    try:
        for request in ('first', 'second', 'first', 'second'):
            with resolver.lock:
                resolver._attachments(file, 'bot', 'room', explicitly_quoted=True, request_id=request)
            next(iter(resolver.attachment_jobs.values()))[0].result(timeout=3)
        assert resolver.attachment_requests[('bot', 'room', 5)] == {'first', 'second'}
        previous = resolver.attachment_jobs[('bot', 'room', 5)][0]
        for request in ('first', 'second'):
            assert resolver._attachments(file, 'bot', 'room', request_id=request)['status'] == 'failed'
            assert resolver.attachment_jobs[('bot', 'room', 5)][0] is previous
    finally:
        resolver.close()


def test_retry_arriving_while_previous_download_runs_is_not_lost():
    calls, release = [], threading.Event()
    def load(*identity):
        calls.append(identity)
        assert release.wait(3)
        return {'status': 'failed'}
    file = {'local_id': 5, 'timestamp': 100, 'message_type': 49,
            'text': '<msg><appmsg><type>6</type></appmsg></msg>'}
    resolver = MessageContentResolver(clock=lambda: 100, attachment_reader=load)
    try:
        resolver._attachments(file, 'bot', 'room', request_id='first')
        resolver._attachments(file, 'bot', 'room', request_id='second')
        release.set()
        next(iter(resolver.attachment_jobs.values()))[0].result(timeout=3)
        resolver._attachments(file, 'bot', 'room', request_id='second')
        next(iter(resolver.attachment_jobs.values()))[0].result(timeout=3)
        assert len(calls) == 2
    finally:
        release.set()
        resolver.close()


def test_packed_quote_type_missing_original_blocks_and_new_request_sees_synced_source():
    source = [None]
    quote = {'local_id': 10, 'timestamp': 100, 'message_type': (57 << 32) | 49,
             'text': '<msg><appmsg><type>57</type><title>看下这个</title>'
                     '<refermsg><svrid>123</svrid></refermsg></appmsg></msg>'}
    resolver = MessageContentResolver(clock=lambda: 100, quote_reader=lambda *_: source[0])
    try:
        resolver.enrich([quote], 'bot', 'room', private=False)
        list(resolver.quote_jobs.values())[-1].result(timeout=3)
        failed = resolver.enrich([quote], 'bot', 'room', private=False)
        assert '未能定位' in required_material_error(failed, [quote])
        source[0] = {'local_id': 5, 'timestamp': 100, 'message_type': 1, 'text': '真实原消息'}
        retry = {**quote, '_manual_reply_attempt': 'retry'}
        resolver.enrich([retry], 'bot', 'room', private=False)
        list(resolver.quote_jobs.values())[-1].result(timeout=3)
        ready = resolver.enrich([retry], 'bot', 'room', private=False)
        assert required_material_error(ready, [retry]) is None
        assert '真实原消息' in render_event(ready[0], [])
    finally:
        resolver.close()


def test_explicit_manual_replay_can_prepare_old_files_and_quotes(tmp_path):
    file = {'local_id': 5, 'timestamp': 1, 'message_type': 49,
            'text': '<msg><appmsg><type>6</type></appmsg></msg>'}
    quote = {'local_id': 10, 'timestamp': 1, 'message_type': 49,
             'text': '<msg><appmsg><type>57</type><refermsg><svrid>123</svrid>'
                     '</refermsg></appmsg></msg>'}
    path = tmp_path / 'old.pdf'
    path.write_bytes(b'original')
    resolver = MessageContentResolver(clock=lambda: 100_000, quote_reader=lambda *_: file,
        attachment_reader=lambda *_: {'status': 'loaded', 'files': [{'path': str(path)}]})
    try:
        untouched = resolver.enrich([file], 'bot', 'room', private=False)
        assert '超过6小时' in untouched[0]['attachments']['error']
        replay = {**quote, '_manual_reply_attempt': 'explicit-old-replay'}
        resolver.enrich([replay], 'bot', 'room', private=False)
        list(resolver.quote_jobs.values())[-1].result(timeout=3)
        resolver.enrich([replay], 'bot', 'room', private=False)
        list(resolver.attachment_jobs.values())[-1][0].result(timeout=3)
        assert 'old.pdf' in render_event(resolver.enrich([replay], 'bot', 'room', private=False)[0], [])
        assert resolver.enrich([{**file, '_manual_reply_attempt': 'direct-old-replay'}],
                               'bot', 'room', private=False)[0]['attachments']['status'] == 'loaded'
    finally:
        resolver.close()


def test_cancelling_queued_attachment_does_not_touch_another_running_download():
    calls, release, entered = [], threading.Event(), threading.Event()
    def load(account, chat, local_id, *, stop_event=None):
        calls.append(local_id)
        entered.set()
        assert release.wait(3)
        assert not stop_event.is_set()
        return {'status': 'loaded', 'files': []}
    first = {'local_id': 1, 'timestamp': 100, 'message_type': 43}
    second = {**first, 'local_id': 2}
    resolver = MessageContentResolver(clock=lambda: 100, attachment_reader=load)
    try:
        resolver.enrich([first, second], 'bot', 'room', private=False)
        assert entered.wait(3)
        resolver.cancel_attachments([second], 'bot', 'room')
        release.set()
        resolver.attachment_jobs[('bot', 'room', 1)][0].result(timeout=3)
        result = resolver.enrich([first, second], 'bot', 'room', private=False)
        assert calls == [1]
        assert result[0]['attachments']['status'] == 'loaded'
        assert '排队已取消' in result[1]['attachments']['error']
    finally:
        release.set()
        resolver.close()


def test_running_attachment_receives_stop_and_retry_can_run_after_it_stops():
    entered = threading.Event()
    calls = []
    def load(*identity, stop_event=None):
        calls.append(identity)
        entered.set()
        if len(calls) == 1:
            assert stop_event.wait(3)
        return {'status': 'loaded', 'files': []}
    message = {'local_id': 1, 'timestamp': 100, 'message_type': 43}
    resolver = MessageContentResolver(clock=lambda: 100, attachment_reader=load)
    try:
        resolver.enrich([message], 'bot', 'room', private=False)
        assert entered.wait(3)
        resolver.cancel_attachments([message], 'bot', 'room')
        resolver.attachment_jobs[('bot', 'room', 1)][0].result(timeout=3)
        assert resolver.enrich([message], 'bot', 'room', private=False)[0]['attachments']['status'] == 'failed'
        retry = {**message, '_manual_reply_attempt': 'retry'}
        resolver.enrich([retry], 'bot', 'room', private=False)
        resolver.attachment_jobs[('bot', 'room', 1)][0].result(timeout=3)
        assert resolver.enrich([retry], 'bot', 'room', private=False)[0]['attachments']['status'] == 'loaded'
        assert len(calls) == 2
    finally:
        resolver.close()


def test_receipt_retention_removes_retry_and_stop_state_but_keeps_running_work():
    entered, release = threading.Event(), threading.Event()
    def load(account, chat, local_id):
        if local_id == 3:
            entered.set()
            assert release.wait(3)
        return {'status': 'failed'}
    resolver = MessageContentResolver(clock=lambda: 100, attachment_reader=load)
    try:
        for local_id in (1, 2):
            resolver.enrich([{'local_id': local_id, 'timestamp': 100, 'message_type': 43}],
                            'bot', 'room', private=False)
            resolver.attachment_jobs[('bot', 'room', local_id)][0].result(timeout=3)
        resolver.enrich([{'local_id': 3, 'timestamp': 100, 'message_type': 43}], 'bot', 'room', private=False)
        assert entered.wait(3)
        assert resolver.prune_completed(max_entries=1) == 2
        assert set(resolver.attachment_jobs) == set(resolver.attachment_stops) == set(resolver.attachment_requests) == {('bot', 'room', 3)}
        assert not resolver.attachment_stops[('bot', 'room', 3)].is_set()
        release.set()
        resolver.attachment_jobs[('bot', 'room', 3)][0].result(timeout=3)
        assert resolver.prune_completed(max_age_seconds=0) == 1
        assert not resolver.attachment_jobs and not resolver.attachment_stops and not resolver.attachment_requests
    finally:
        release.set()
        resolver.close()


def test_cancelled_request_rejects_late_quote_material_but_new_task_can_retry(tmp_path):
    calls, release = [], threading.Event()
    source = {'local_id': 5, 'timestamp': 1, 'message_type': 49,
              'text': '<msg><appmsg><type>6</type></appmsg></msg>'}
    quote = {'local_id': 10, 'timestamp': 100, 'message_type': 49,
             'text': '<msg><appmsg><type>57</type><refermsg><svrid>123</svrid></refermsg></appmsg></msg>'}
    path = tmp_path / 'original.html'
    path.write_text('original', encoding='utf-8')
    def quote_reader(*args):
        assert release.wait(3)
        return source
    def reader(*args):
        calls.append(args)
        return {'status': 'loaded', 'files': [{'path': str(path)}]}
    resolver = MessageContentResolver(clock=lambda: 100, quote_reader=quote_reader, attachment_reader=reader)
    try:
        old = {**quote, '_attachment_request_id': 'cancelled-task'}
        resolver.enrich([old], 'bot', 'room', private=False)
        resolver.cancel_request('bot', 'room', 'cancelled-task')
        release.set()
        list(resolver.quote_jobs.values())[-1].result(timeout=3)
        blocked = resolver.enrich([old], 'bot', 'room', private=False)
        assert '所属任务已取消' in required_material_error(blocked, [old]) and calls == []
        new = {**quote, '_attachment_request_id': 'new-task'}
        resolver.enrich([new], 'bot', 'room', private=False)
        list(resolver.quote_jobs.values())[-1].result(timeout=3)
        resolver.enrich([new], 'bot', 'room', private=False)
        list(resolver.attachment_jobs.values())[-1][0].result(timeout=3)
        assert required_material_error(resolver.enrich([new], 'bot', 'room', private=False), [new]) is None
        assert len(calls) == 1
    finally:
        release.set()
        resolver.close()


def test_fresh_task_retries_failed_original_once_and_old_cancel_cannot_stop_it():
    calls, entered, release = [], threading.Event(), threading.Event()
    def load(*args, stop_event=None):
        calls.append(args)
        if len(calls) == 1:
            return {'status': 'failed', 'error': 'temporarily unavailable'}
        entered.set()
        assert release.wait(3)
        assert not stop_event.is_set()
        return {'status': 'loaded', 'files': []}
    message = {'local_id': 1, 'timestamp': 100, 'message_type': 43}
    resolver = MessageContentResolver(clock=lambda: 100, attachment_reader=load)
    try:
        old = {**message, '_attachment_request_id': 'first'}
        resolver.enrich([old], 'bot', 'room', private=False)
        resolver.attachment_jobs[('bot', 'room', 1)][0].result(timeout=3)
        assert resolver.enrich([old], 'bot', 'room', private=False)[0]['attachments']['status'] == 'failed'
        new = {**message, '_attachment_request_id': 'second'}
        resolver.enrich([new], 'bot', 'room', private=False)
        assert entered.wait(3)
        resolver.cancel_request('bot', 'room', 'first')
        resolver.cancel_attachments([message], 'bot', 'room')  # stale unowned compatibility caller
        resolver.cancel_attachments([old], 'bot', 'room')
        resolver.cancel_attachments([{'_attachment_request_id': 'first', 'quoted_source': message}], 'bot', 'room')
        release.set()
        resolver.attachment_jobs[('bot', 'room', 1)][0].result(timeout=3)
        assert resolver.enrich([new], 'bot', 'room', private=False)[0]['attachments']['status'] == 'loaded'
        assert len(calls) == 2
    finally:
        release.set()
        resolver.close()


def test_invalid_quote_id_blocks_without_archive_query():
    def unexpected(*args):
        raise AssertionError('Invalid ID must never reach the provider')
    quote = {'local_id': 10, 'timestamp': 100, 'message_type': 49,
             'text': '<msg><appmsg><type>57</type><refermsg><svrid>-1</svrid>'
                     '</refermsg></appmsg></msg>'}
    resolver = MessageContentResolver(clock=lambda: 100, quote_reader=unexpected)
    try:
        enriched = resolver.enrich([quote], 'bot', 'room', private=False)
        assert '原消息 ID' in required_material_error(enriched, [quote])
        assert not resolver.quote_jobs
    finally:
        resolver.close()


def test_file_preflight_has_no_keyword_bypass_and_checks_real_original(tmp_path):
    question = {'message_type': 1, 'text': '这个怎么实现的？'}
    file = {'message_type': 49, 'text': '<msg><appmsg><type>6</type></appmsg></msg>'}
    assert required_material_error([file], [question])
    file['attachments'] = {'kind': 'file', 'status': 'loaded', 'files': []}
    assert '没有原件路径' in required_material_error([file], [question])
    path = tmp_path / 'original.html'
    file['attachments']['files'] = [{'path': str(path)}]
    assert '不可读取' in required_material_error([file], [question])
    path.write_text('<html>真实原件</html>', encoding='utf-8')
    assert required_material_error([file], [question]) is None
    path.unlink()
    assert required_material_error([file], [question])  # 缓存状态成功，但原件已消失。


def test_new_task_repairs_stale_success_once_and_reuses_readable_original(tmp_path):
    path = tmp_path / 'original.html'
    calls = []
    def load(*args):
        calls.append(args)
        if len(calls) == 2:
            return {'status': 'failed', 'error': 'temporarily offline'}
        path.write_text('original', encoding='utf-8')
        return {'status': 'loaded', 'files': [{'path': str(path)}]}
    resolver = MessageContentResolver(clock=lambda: 100, attachment_reader=load)
    base = {'local_id': 5, 'timestamp': 100, 'message_type': 49,
            'text': '<msg><appmsg><type>6</type></appmsg></msg>'}
    key = ('bot', 'room', 5)
    def enrich(owner):
        return resolver.enrich([{**base, '_attachment_request_id': owner}], 'bot', 'room', private=False)
    try:
        enrich('first')
        resolver.attachment_jobs[key][0].result(timeout=3)
        assert required_material_error(enrich('first'), []) is None
        assert required_material_error(enrich('reuse'), []) is None
        assert len(calls) == 1  # Existing readable material never redownloads.
        path.unlink()
        enrich('repair')
        resolver.attachment_jobs[key][0].result(timeout=3)
        for _ in range(3):
            assert 'temporarily offline' in required_material_error(enrich('repair'), [])
        assert len(calls) == 2  # A failed repair does not spin on each poll.
        enrich('retry')
        resolver.attachment_jobs[key][0].result(timeout=3)
        assert required_material_error(enrich('retry'), []) is None
        assert len(calls) == 3
    finally:
        resolver.close()


@pytest.mark.parametrize('datatype', ['2', '4', '8'])
@pytest.mark.parametrize('nested', [False, True])
def test_merged_forward_cannot_claim_success_with_missing_file_exports(datatype, nested):
    from xml.sax.saxutils import escape
    record = f'<recordinfo><datalist><dataitem datatype="{datatype}"/></datalist></recordinfo>'
    if nested:
        record = '<recordinfo><dataitem datatype="17"><recordxml>' + escape(record) + '</recordxml></dataitem></recordinfo>'
    forward = {'message_type': 49, 'text': '<msg><appmsg><type>19</type><recorditem>'
               + escape(record) + '</recorditem></appmsg></msg>',
               'attachments': {'kind': 'merged_forward', 'status': 'loaded', 'files': []}}
    assert '没有原件路径' in required_material_error([forward], [])
    forward['text'] = '<msg><appmsg><type>19</type></appmsg></msg>'
    assert required_material_error([forward], []) is None  # 纯文字转发无需导出原件。

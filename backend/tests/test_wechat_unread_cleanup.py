import pytest

from backend.core.messaging import wechat_agent, wechat_media_delivery, wechat_unread_cleanup as cleanup


def test_batches_all_configured_accounts_and_checks_completion(monkeypatch):
    monkeypatch.setattr(wechat_agent, 'load_config', lambda: {'enabled': True, 'accounts': ['a', 'b', 'a']})
    calls = []
    def clear(**kwargs):
        calls.append(kwargs['sender_account_id'])
        return {'remaining_targets': [], 'results': [{'status': 'cleared'}], 'visual_verified': True}
    monkeypatch.setattr(wechat_media_delivery, 'clear_unread', clear)
    result = cleanup.run_unread_cleanup()
    assert calls == ['a', 'b']
    assert result['status'] == 'completed'


def test_partial_or_offline_cannot_report_success(monkeypatch):
    monkeypatch.setattr(wechat_agent, 'load_config', lambda: {'enabled': True, 'accounts': ['a']})
    monkeypatch.setattr(wechat_media_delivery, 'clear_unread', lambda **kw: {
        'remaining_targets': [{'name': '未找到群'}], 'results': [{'status': 'not_visible'}]})
    with pytest.raises(RuntimeError, match='未通过验收'):
        cleanup.run_unread_cleanup()


@pytest.mark.parametrize('reason,completed', [('scan_budget_exhausted', True), ('unresolved_visual_badge', False)])
def test_continue_only_after_progress_and_a_batch_limit(monkeypatch, reason, completed):
    monkeypatch.setattr(wechat_agent, 'load_config', lambda: {'enabled': True, 'accounts': ['a']})
    calls = []

    def clear(**kwargs):
        calls.append(kwargs['sender_account_id'])
        if len(calls) == 1:
            return {'remaining_targets': [{'name': '待处理'}], 'results': [{'status': 'cleared'}],
                    'visual_verified': False, 'verification': {'reason': reason}}
        return {'remaining_targets': [], 'results': [], 'visual_verified': True}

    monkeypatch.setattr(wechat_media_delivery, 'clear_unread', clear)
    if completed:
        assert cleanup.run_unread_cleanup()['status'] == 'completed'
        assert calls == ['a', 'a']
    else:
        with pytest.raises(RuntimeError, match=reason):
            cleanup.run_unread_cleanup()
        assert calls == ['a']


def test_daily_schedule_and_local_job_are_registered():
    from backend.core.jobs.scheduler import get_background_task_spec, _default_background_task_schedule_policy
    from backend.core.jobs.local_runtime import get_local_job_spec
    assert get_background_task_spec(cleanup.TASK_KEY).action == cleanup.enqueue_unread_cleanup
    policy = _default_background_task_schedule_policy(cleanup.TASK_KEY)
    assert policy['trigger'] == {'type': 'daily', 'time': '03:30'}
    assert get_local_job_spec(cleanup.JOB_TYPE).title == '微信未读红点清理'


def test_gui_cleanup_never_reads_archive_or_native_layout(monkeypatch):
    from pyxllib.autogui import wechat_accounts
    from pyxllib.autogui import weixin4_instrumentation as native
    from backend.core.messaging.wechat_vision import window, context, unread, actions
    from contextlib import nullcontext
    from types import SimpleNamespace
    deny = lambda *a, **kw: pytest.fail('GUI清红点不得读取数据库或解析DLL')
    monkeypatch.setattr(wechat_accounts, 'get_account_storage', deny)
    monkeypatch.setattr(wechat_accounts, 'check_account', deny)
    monkeypatch.setattr(native, 'preflight', deny)
    monkeypatch.setattr(native, 'resolve_sender', lambda account: {'pid': 123})
    monkeypatch.setattr(wechat_media_delivery, 'hold_resource', lambda *a, **kw: nullcontext(SimpleNamespace(check=lambda: None)))
    monkeypatch.setattr(window.WeChatWindows, 'open', lambda *a, **kw: nullcontext(object()))
    monkeypatch.setattr(context, 'WeChatContext', lambda w: w)
    monkeypatch.setattr(actions, 'leave_moments', lambda c: None)
    def sweep(c, identities, **kwargs):
        assert identities is None and 'readback' not in kwargs
        return {'verified': True, 'remaining': [], 'results': []}
    monkeypatch.setattr(unread, 'sweep_unread', sweep)
    assert wechat_media_delivery.clear_unread(sender_account_id='a')['verification_source'] == 'screenshot'


def test_cancelled_job_does_not_even_refresh_snapshot(monkeypatch):
    from pyxllib.autogui import wechat_accounts
    from backend.core.jobs.local_runtime import LocalJobCancelledError
    error = LocalJobCancelledError('cancelled')
    monkeypatch.setattr(wechat_accounts, 'get_account_storage', lambda account: pytest.fail('already cancelled'))
    def cancel():
        raise error
    with pytest.raises(LocalJobCancelledError) as captured:
        wechat_media_delivery.clear_unread(sender_account_id='a', cancel_check=cancel)
    assert captured.value is error


def test_empty_archive_still_requires_visual_verification(monkeypatch):
    from pyxllib.autogui import wechat_accounts
    from types import SimpleNamespace
    storage = SimpleNamespace(session_unread=lambda **kwargs: {}, list_sessions=lambda **kwargs: [])
    monkeypatch.setattr(wechat_accounts, 'get_account_storage', lambda account: storage)
    def verify(*args, **kwargs):
        raise RuntimeError('visual verification required')
    monkeypatch.setattr(wechat_media_delivery, 'hold_resource', verify)
    with pytest.raises(RuntimeError, match='visual verification required'):
        wechat_media_delivery.clear_unread(sender_account_id='a')


def test_filtered_empty_target_list_cannot_be_a_success_receipt(monkeypatch):
    monkeypatch.setattr(wechat_agent, 'load_config', lambda: {'enabled': True, 'accounts': ['a']})
    monkeypatch.setattr(wechat_media_delivery, 'clear_unread', lambda **kwargs: {
        'remaining_targets': [], 'results': [], 'visual_verified': False,
        'verification': {'reason': 'unresolved_visual_badge', 'remaining': ['service'], 'screenshot_path': 'proof.png'}})
    with pytest.raises(RuntimeError, match='unresolved_visual_badge') as captured:
        cleanup.run_unread_cleanup()
    assert captured.value.diagnostics['evidence_path'] == 'proof.png'

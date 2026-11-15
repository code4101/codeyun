import pytest

from backend.core.messaging import wechat_agent, wechat_media_delivery, wechat_unread_cleanup as cleanup


def test_batches_all_configured_accounts_and_checks_completion(monkeypatch):
    monkeypatch.setattr(wechat_agent, 'load_config', lambda: {'enabled': True, 'accounts': ['a', 'b', 'a']})
    calls = []
    def clear(**kwargs):
        calls.append(kwargs['sender_account_id'])
        return {'remaining_targets': ['more'] if len(calls) == 1 else [],
                'results': [{'status': 'cleared'}], 'visual_verified': len(calls) != 1}
    monkeypatch.setattr(wechat_media_delivery, 'clear_unread', clear)
    result = cleanup.run_unread_cleanup()
    assert calls == ['a', 'a', 'b']
    assert result['status'] == 'completed'


def test_partial_or_offline_cannot_report_success(monkeypatch):
    monkeypatch.setattr(wechat_agent, 'load_config', lambda: {'enabled': True, 'accounts': ['a']})
    monkeypatch.setattr(wechat_media_delivery, 'clear_unread', lambda **kw: {
        'remaining_targets': [{'name': '未找到群'}], 'results': [{'status': 'not_visible'}]})
    with pytest.raises(RuntimeError, match='未通过验收'):
        cleanup.run_unread_cleanup()


def test_daily_schedule_and_local_job_are_registered():
    from backend.core.jobs.scheduler import get_background_task_spec, _default_background_task_schedule_policy
    from backend.core.jobs.local_runtime import get_local_job_spec
    assert get_background_task_spec(cleanup.TASK_KEY).action == cleanup.enqueue_unread_cleanup
    policy = _default_background_task_schedule_policy(cleanup.TASK_KEY)
    assert policy['trigger'] == {'type': 'daily', 'time': '03:30'}
    assert get_local_job_spec(cleanup.JOB_TYPE).title == '微信未读红点清理'


def test_failed_snapshot_never_uses_stale_unread_or_enters_gui(monkeypatch):
    from pyxllib.autogui import wechat_accounts
    class Storage:
        def session_unread(self, *, refresh):
            assert refresh is True
            raise RuntimeError('未读状态同步失败')
    monkeypatch.setattr(wechat_accounts, 'get_account_storage', lambda account: Storage())
    monkeypatch.setattr(wechat_media_delivery, 'hold_resource', lambda *args, **kwargs: pytest.fail('不应操作 GUI'))
    with pytest.raises(RuntimeError, match='未读状态同步失败'):
        wechat_media_delivery.clear_unread(sender_account_id='a')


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

"""night15: the desktop GUI lease is strictly exclusive and every WeChat input requires it."""
import pytest

from backend.core.runtime import resource_leases as rl
from backend.core.runtime.resource_leases import (DESKTOP_GUI_RESOURCE, LeaseError, ResourceLeaseStore,
                                                  hold_resource, require_held)


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.delenv(rl.SESSION_TOKEN_ENV, raising=False)
    store = ResourceLeaseStore(tmp_path)
    monkeypatch.setattr(rl, 'ResourceLeaseStore', lambda *a, **k: store)
    return store


def test_second_holder_gets_busy_naming_session_and_pid(store, monkeypatch):
    monkeypatch.setenv(rl.SESSION_TAG_ENV, 'codeyun-c6')
    with hold_resource(DESKTOP_GUI_RESOURCE, 'probe-a', store=store):
        monkeypatch.setenv(rl.SESSION_TAG_ENV, 'codeyun-9b')
        with pytest.raises(LeaseError) as busy:
            with hold_resource(DESKTOP_GUI_RESOURCE, 'probe-b', wait_seconds=0, store=store):
                pass
        assert busy.value.code == 'resource_busy'
        assert 'probe-a' in busy.value.holder and 'session=codeyun-c6' in busy.value.holder
        assert 'pid' in busy.value.holder
    assert not store.status(DESKTOP_GUI_RESOURCE)['active']


def test_require_held_outside_lease_fails_closed(store):
    with pytest.raises(LeaseError) as missing:
        require_held(DESKTOP_GUI_RESOURCE)
    assert missing.value.code == 'lease_required'
    with hold_resource(DESKTOP_GUI_RESOURCE, 'task', store=store) as lease:
        assert require_held(DESKTOP_GUI_RESOURCE) is lease
        store.release(DESKTOP_GUI_RESOURCE, lease.token)  # replaced / released elsewhere
        with pytest.raises(LeaseError):
            require_held(DESKTOP_GUI_RESOURCE)
    with pytest.raises(LeaseError):
        require_held(DESKTOP_GUI_RESOURCE)


def test_session_token_spans_scripts_and_blocks_other_session(store, monkeypatch):
    grant = store.acquire(DESKTOP_GUI_RESOURCE, 'session codeyun-c6')
    monkeypatch.setenv(rl.SESSION_TOKEN_ENV, grant['token'])
    for _ in range(2):  # two scripts of the same session: the grant survives both
        with hold_resource(DESKTOP_GUI_RESOURCE, 'script', store=store):
            require_held(DESKTOP_GUI_RESOURCE)
        assert store.status(DESKTOP_GUI_RESOURCE)['active']
    monkeypatch.delenv(rl.SESSION_TOKEN_ENV)
    with pytest.raises(LeaseError) as busy:  # the other session, between the scripts
        with hold_resource(DESKTOP_GUI_RESOURCE, 'other', wait_seconds=0, store=store):
            pass
    assert busy.value.code == 'resource_busy'
    monkeypatch.setenv(rl.SESSION_TOKEN_ENV, 'stale')
    with pytest.raises(LeaseError) as stale:  # a wrong session token never silently acquires
        with hold_resource(DESKTOP_GUI_RESOURCE, 'script', store=store):
            pass
    assert stale.value.code == 'not_owner'


def test_window_inputs_and_actions_refuse_without_lease(store, monkeypatch):
    from backend.core.messaging.wechat_vision import actions, window
    windows = window.WeChatWindows('a', 1, 2)
    for call in (lambda: windows.click(5, 1, 1), lambda: windows.scroll(5, 1, 1, 120),
                 lambda: windows.key(5, 13), lambda: windows.type_text(5, 'x'), lambda: windows.close(5),
                 lambda: windows.drag(5, 1, 1, 9)):
        with pytest.raises(LeaseError, match='lease_required'):
            call()
    with pytest.raises(LeaseError, match='lease_required'):
        with window.WeChatWindows.open('a', pid=1, standard_size=None):
            pass

    class Ctx:
        pass
    ctx = Ctx()
    ctx.windows = windows
    for action, args in ((actions.open_chat, ('群',)), (actions.send_text, ('群', 'hi')),
                         (actions.forward_text, ('群', 'k', '人')), (actions.recall_message, ('群', 'k')),
                         (actions.send_sticker, ('群',)), (actions.open_forward_record, ('t', '10-30 18:34')),
                         (actions.share_link, ('群', 'k', '人')), (actions.forward_merged, ('群', ['k'], '人'))):
        with pytest.raises(LeaseError, match='lease_required'):
            action(ctx, *args) if action is not actions.share_link else action(ctx, *args, card_host='h')

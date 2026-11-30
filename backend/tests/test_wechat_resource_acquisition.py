"""GUI prose and thumbnails cannot masquerade as verified original downloads."""
import threading
from functools import partial
from unittest.mock import Mock

import pytest

from backend.core.messaging import wechat_resource_acquisition as api
from pyxllib.autogui import wechat_accounts


ENTRIES = [{"data_index": 2, "datatype": 2, "full_md5": "image", "data_size": 10},
           {"data_index": 4, "datatype": 4, "full_md5": "video", "data_size": 20}]


def test_prepare_ordinary_image_uses_exact_message_identity(monkeypatch):
    storage = Mock()
    storage.list_messages.return_value = {"items": [{"local_id": 5, "local_type_normalized": 3,
        "sender_username": "owner", "sender_name": "Owner", "create_time_text": "2026-10-06 15:18:43"}]}
    storage.list_chats.return_value = [{"username": "chat", "name": "ProjectGraph"}]
    storage.message_resources.return_value = {"items": [{"data_index": "0", "export": {
        "kind": "image", "variant": "thumbnail", "readable": True}}]}
    monkeypatch.setattr(wechat_accounts, "get_account_storage", lambda _: storage)
    plan = api.prepare_resource_acquisition("account", "chat", 5)
    assert plan["message_kind"] == "image" and plan["sender_id"] == "owner"
    assert api.pending_attachments(plan["entries"], plan["reference_resources"])
    resources = {"items": [{"data_index": "0", "export": {
        "kind": "image", "variant": "high", "readable": True}}]}
    assert api.pending_attachments(plan["entries"], resources) == []


def test_unnamed_group_resolves_members_by_account_and_rejects_duplicate_rosters(monkeypatch):
    storage = Mock()
    chat_id, other = '100@chatroom', '200@chatroom'
    storage.list_chats.return_value = [{'username': chat_id, 'name': chat_id}]
    storage.list_sessions.return_value = storage.list_chats.return_value + [{'username': 'owner', 'name': '代号'}]
    storage.group_members.return_value = [{'username': owner, 'display_name': ''}
                                          for owner in ('bot', 'owner', 'peer')]
    storage.list_messages.side_effect = lambda _, **q: {'items': (
        [{'local_id': 5, 'local_type': 3}] if 'local_id' in q else
        [{'sender_username': 'peer', 'sender_name': '群友🍭'}])}
    monkeypatch.setattr(wechat_accounts, 'get_account_storage', lambda _: storage)

    plan = api.prepare_resource_acquisition('bot', chat_id, 5)
    assert plan['chat_id'] == chat_id
    assert plan['chat_name'] == '代号、群友🍭' and plan['chat_members'] == ('代号', '群友🍭')
    storage.list_sessions.return_value.append({'username': other, 'name': other})
    with pytest.raises(ValueError, match='成员相同'):
        api.prepare_resource_acquisition('bot', chat_id, 5)


def test_gui_target_uses_roster_when_session_name_is_a_member_label():
    storage = Mock()
    chat_id = '100@chatroom'
    storage.list_chats.return_value = [{'username': chat_id, 'name': '群友🍭'}]
    storage.list_sessions.return_value = [{'username': 'owner', 'name': '代号'},
                                          {'username': 'peer', 'name': 'peer'}]
    storage.group_members.return_value = [{'username': owner, 'display_name': ''}
                                          for owner in ('bot', 'owner', 'peer')]
    storage.list_messages.return_value = {'items': [{'sender_username': 'peer', 'sender_name': '群友🍭'}]}

    assert api.gui_chat_target(storage, 'bot', chat_id) == ('代号、群友🍭', ('代号', '群友🍭'))

    storage.list_chats.return_value = [{'username': chat_id, 'name': '真实群名'}]
    storage.group_members.return_value = [{'username': owner, 'display_name': ''}
                                          for owner in ('bot', 'owner', 'peer', 'third', 'fourth')]
    assert api.gui_chat_target(storage, 'bot', chat_id) == ('真实群名', ())


def test_verified_received_nested_image_does_not_require_sender_byte_identity():
    container = {'data_index': 2, 'datatype': 17}
    image = {'data_index': '2_1', 'record_path': [2], 'datatype': 2, 'data_size': 390298, 'full_md5': 'sender'}
    asset = {'readable': True, 'kind': 'image', 'variant': 'standard', 'decoded_size': 240779,
             'md5': 'received', 'forward_data_index': '2_1', 'verified_forward_image_payload': True}
    def pending(export):
        return api.pending_attachments([container, image], {'items': [{'data_index': '2_1', 'export': export}]})
    assert pending(asset) == []
    assert pending({**asset, 'variant': 'thumbnail'})[0]['data_index'] == '2_1'
    assert pending({**asset, 'forward_data_index': '2_2'})[0]['data_index'] == '2_1'
    assert pending({**asset, 'verified_forward_image_payload': False})[0]['data_index'] == '2_1'
    assert api.pending_attachments([container], {})[0]['kind'] == 'unsupported'


def test_prepare_rejects_unexplained_non_media_type(monkeypatch):
    storage = Mock()
    storage.list_messages.return_value = {"items": [{"local_id": 5, "local_type_normalized": 1}]}
    monkeypatch.setattr(wechat_accounts, "get_account_storage", lambda _: storage)
    with pytest.raises(ValueError, match="普通图片"):
        api.prepare_resource_acquisition("account", "chat", 5)


def test_prepare_ordinary_file_keeps_name_size_and_digest(monkeypatch):
    storage = Mock()
    storage.list_messages.return_value = {"items": [{"local_id": 5, "local_type_normalized": 49,
        "appmsg": {"app_type": 6, "title": "settings.json", "total_size": 1987, "md5": "digest"}}]}
    storage.list_chats.return_value = [{"username": "chat", "name": "Owner"}]
    monkeypatch.setattr(wechat_accounts, "get_account_storage", lambda _: storage)
    plan = api.prepare_resource_acquisition("account", "chat", 5)
    assert plan['message_kind'] == 'file'
    assert plan['entries'] == [{"data_index": "0", "datatype": 8, "file_name": "settings.json",
                                "data_size": 1987, "full_md5": "digest"}]


def test_cached_original_remains_readable_without_native_or_visible_chat(monkeypatch):
    """Exercise the real plan builder: mocking it hid a pre-cache native poll."""
    storage = Mock()
    storage.list_messages.return_value = {'items': [{'local_id': 5, 'local_type': 49,
        'appmsg': {'app_type': 6, 'title': 'source.html', 'total_size': 7, 'md5': 'digest'}}]}
    storage.message_resources.return_value = {'items': [{'data_index': '0', 'export': {
        'kind': 'file', 'readable': True, 'size': 7, 'md5': 'digest'}}]}
    storage.poll_updates.side_effect = AssertionError('offline identity must not block cached originals')
    storage.list_chats.side_effect = AssertionError('cached reads do not need unique visible names')
    monkeypatch.setattr(wechat_accounts, 'get_account_storage', lambda _: storage)
    check = Mock(side_effect=AssertionError('no native action for a complete cache'))
    monkeypatch.setattr(wechat_accounts, 'check_account', check)
    result = api.acquire_message_resources('account', 'chat', 5, allow_gui=True)
    assert result['complete'] and result['transport'] == 'cache'
    storage.poll_updates.assert_not_called()
    check.assert_not_called()
    # Missing bytes still require the original GUI identity gate.
    storage.message_resources.return_value = {'items': []}
    storage.list_chats.side_effect = None
    storage.list_chats.return_value = [{'username': 'chat', 'name': 'Duplicate'},
                                      {'username': 'other', 'name': 'Duplicate'}]
    with pytest.raises(ValueError, match='名称重复'):
        api.acquire_message_resources('account', 'chat', 5, allow_gui=True)
    check.assert_not_called()


def test_absent_exact_message_refreshes_once_and_never_substitutes_neighbor(monkeypatch):
    storage = Mock()
    storage.list_messages.side_effect = [{'items': []}, {'items': [{'local_id': 6}]}]
    monkeypatch.setattr(wechat_accounts, 'get_account_storage', lambda _: storage)
    with pytest.raises(ValueError, match='唯一的目标消息'):
        api.prepare_resource_acquisition('account', 'chat', 5)
    storage.poll_updates.assert_called_once_with()
    assert storage.list_messages.call_count == 2


def assets(*, ready=True):
    return {"items": [{"data_index": str(index), "export": {
        "kind": kind, "variant": "standard" if ready else "thumbnail", "readable": True,
        "md5": kind, "decoded_size": size, "size": size + 31}}
        for index, kind, size in ((2, "image", 10), (4, "video", 20))]}


@pytest.mark.parametrize("damage", ["thumbnail", "md5", "decoded_size", "readable", "wrong_index"])
def test_original_identity_and_bytes_are_required(damage):
    value = assets()
    export = value["items"][0]["export"]
    if damage == "thumbnail":
        export["variant"] = "thumbnail"
    elif damage == "wrong_index":
        value["items"][0]["data_index"] = "3"
    else:
        export[damage] = False if damage == "readable" else "wrong"
    assert api.pending_attachments(ENTRIES, value) == [{"data_index": 2, "datatype": 2, "kind": "image"}]


@pytest.fixture
def acquisition(monkeypatch, tmp_path):
    monkeypatch.setattr(api, 'hold_resource', partial(api.hold_resource, store=api.ResourceLeaseStore(tmp_path)))
    storage = Mock()
    storage.message_resources.return_value = assets()
    monkeypatch.setattr(wechat_accounts, "get_account_storage", lambda _: storage)
    check = Mock(return_value={"sender": {"pid": 42}, "recipients": {"chat": "chat"}})
    monkeypatch.setattr(wechat_accounts, "check_account", check)
    monkeypatch.setattr(api, "account_windows", lambda pid: [123] if pid == 42 else [])
    monkeypatch.setattr(api, "prepare_resource_acquisition", lambda *args, **kwargs: {
        "account_id": "account", "chat_id": "chat", "local_id": 35, "entries": ENTRIES})
    return storage, check


def test_cached_read_never_opens_gui(acquisition):
    gui = Mock(side_effect=AssertionError("cached files must not invoke GUI"))
    value = api.acquire_message_resources("account", "chat", 35, allow_gui=True, gui_download=gui)
    assert value["complete"] and value["transport"] == "cache"
    acquisition[1].assert_not_called()


def test_missing_files_without_consent_do_not_open_gui(acquisition):
    acquisition[0].message_resources.return_value = assets(ready=False)
    gui = Mock()
    value = api.acquire_message_resources("account", "chat", 35, gui_download=gui)
    assert not value["complete"]
    gui.assert_not_called()


def test_download_receipt_needs_exact_readback(acquisition):
    acquisition[0].message_resources.return_value = assets(ready=False)
    value = api.acquire_message_resources("account", "chat", 35, allow_gui=True,
        gui_download=lambda *_: {"target_verified": True, "restored": True})
    assert not value["complete"] and len(value["pending"]) == 2


def test_download_then_readback_and_safe_retry(acquisition):
    storage, check = acquisition
    storage.message_resources.side_effect = [assets(ready=False), assets(ready=False), assets()]
    gui = Mock(return_value={"target_verified": True, "restored": True})
    value = api.acquire_message_resources("account", "chat", 35, allow_gui=True, gui_download=gui)
    assert value["complete"] and value["pending"] == []
    assert gui.call_args.args[0]["allowed_window_ids"] == [123]
    storage.message_resources.side_effect = None
    second = api.acquire_message_resources("account", "chat", 35, allow_gui=True, gui_download=gui)
    assert second["complete"] and gui.call_count == 1


def test_executor_exception_still_reads_submitted_effects(acquisition):
    storage, _ = acquisition
    storage.message_resources.side_effect = [assets(ready=False), assets(ready=False), assets()]
    gui = Mock(side_effect=InterruptedError("interrupted after download"))
    value = api.acquire_message_resources("account", "chat", 35, allow_gui=True, gui_download=gui)
    assert not value["complete"] and value["pending"] == []
    assert "interrupted" in value["gui"]["error"]
    assert storage.message_resources.call_count == 3


@pytest.mark.parametrize('downloaded', [True, False])
def test_native_refresh_failure_still_exports_downloaded_bytes(acquisition, downloaded):
    storage, _ = acquisition
    storage.poll_updates.side_effect = RuntimeError('account disappeared after click')
    storage.message_resources.side_effect = [assets(ready=False), assets(ready=False), assets(ready=downloaded)]
    gui = Mock(return_value={'target_verified': True, 'restored': True})
    result = api.acquire_message_resources('account', 'chat', 35, allow_gui=True, gui_download=gui)
    assert result['complete'] is downloaded
    assert bool(result['pending']) is not downloaded
    assert result['readback_errors'] == [{'phase': 'archive_refresh', 'error_type': 'RuntimeError',
                                        'error': 'account disappeared after click'}]
    assert storage.message_resources.call_count == 3 and gui.call_count == 1


def test_export_failure_preserves_first_gui_failure_and_pending_identity(acquisition):
    storage, _ = acquisition
    storage.message_resources.side_effect = [assets(ready=False), assets(ready=False), OSError('export unavailable')]
    storage.poll_updates.side_effect = RuntimeError('refresh unavailable')
    failure = RuntimeError('cannot activate window')
    failure.diagnostics = {'reason': 'foreground_refused'}
    result = api.acquire_message_resources('account', 'chat', 35, allow_gui=True,
                                           gui_download=Mock(side_effect=failure))
    assert not result['complete'] and len(result['pending']) == 2
    assert result['gui']['error'] == 'cannot activate window'
    assert result['gui']['diagnostics'] == failure.diagnostics
    assert [e['phase'] for e in result['readback_errors']] == ['archive_refresh', 'resource_export']


def test_cancelled_before_gui_and_unsupported_types(acquisition):
    stop = threading.Event()
    stop.set()
    with pytest.raises(InterruptedError):
        api.acquire_message_resources("account", "chat", 35, allow_gui=True, force_gui=True, stop_event=stop)
    acquisition[1].assert_not_called()
    assert api.pending_attachments([{"data_index": 1, "datatype": 37}], assets()) == [
        {"data_index": 1, "datatype": 37, "kind": "unsupported"}]


def test_forwarded_file_requires_exact_index_size_and_optional_digest():
    entries = [{"data_index": 17, "datatype": 8, "data_size": 1987}]
    value = {"items": [{"data_index": "17", "export": {
        "kind": "file", "readable": True, "decoded_size": 1987}}]}
    assert api.pending_attachments(entries, value) == []
    value['items'][0]['export']['decoded_size'] = 10
    assert api.pending_attachments(entries, value)[0]['kind'] == 'file'
    value['items'][0]['export']['decoded_size'] = 1987
    value['items'][0]['data_index'] = '22'
    assert api.pending_attachments(entries, value)


def test_wrong_target_stops_before_gui(acquisition):
    acquisition[1].return_value["recipients"] = {"chat": "other"}
    gui = Mock()
    with pytest.raises(ValueError, match="核验不一致"):
        api.acquire_message_resources("account", "chat", 35, allow_gui=True, force_gui=True, gui_download=gui)
    gui.assert_not_called()


@pytest.mark.parametrize('outcome', ['scene_failure', 'native_failure'])
def test_engineering_failure_never_silently_starts_ai(acquisition, monkeypatch, outcome, caplog):
    acquisition[0].message_resources.return_value = assets(ready=False)
    evidence = {'reason': 'different_windows_session', 'session_id': 1, 'target_session_id': 2}
    def vision(plan, stop, timeout):
        if outcome == 'native_failure':
            failure = RuntimeError('cannot focus')
            failure.diagnostics = evidence
            raise failure
        return {'error': 'scene unavailable'}
    fallback = Mock(side_effect=AssertionError('AI execution requires explicit selection'))
    monkeypatch.setitem(api.GUI_EXECUTORS, 'vision', vision)
    monkeypatch.setattr(api, '_computer_use_download', fallback)
    result = api.acquire_message_resources('account', 'chat', 35, allow_gui=True, timeout=10)
    fallback.assert_not_called()
    assert result['transport'] == 'vision' and not result['complete']
    if outcome == 'native_failure':
        assert result['gui']['diagnostics'] == evidence
        assert 'different_windows_session' in caplog.text


def test_ai_executor_can_be_explicitly_selected(acquisition, monkeypatch):
    acquisition[0].message_resources.side_effect = [assets(ready=False), assets(ready=False), assets()]
    selected = Mock(return_value={'target_verified': True, 'restored': True})
    monkeypatch.setattr(api, '_computer_use_download', selected)
    result = api.acquire_message_resources('account', 'chat', 35, allow_gui=True, executor='computer-use')
    assert selected.call_count == 1 and result['transport'] == 'computer-use' and result['complete']


def test_invalid_executor_rejected_before_archive_or_gui(acquisition):
    with pytest.raises(ValueError, match='未知附件执行器'):
        api.acquire_message_resources('account', 'chat', 35, executor='typo')
    acquisition[0].message_resources.assert_not_called()


def test_cancelled_executor_does_not_start_fallback(acquisition, monkeypatch):
    acquisition[0].message_resources.return_value = assets(ready=False)
    stop = threading.Event()

    def vision(*args):
        stop.set()
        return {'error': 'cancelled'}

    fallback = Mock()
    monkeypatch.setitem(api.GUI_EXECUTORS, 'vision', vision)
    monkeypatch.setattr(api, '_computer_use_download', fallback)
    api.acquire_message_resources('account', 'chat', 35, allow_gui=True, stop_event=stop)
    fallback.assert_not_called()


@pytest.mark.parametrize("gui", [{"target_verified": False, "restored": True},
                                 {"target_verified": True, "restored": False}])
def test_gui_failure_is_not_hidden_by_existing_cache(acquisition, gui):
    value = api.acquire_message_resources("account", "chat", 35, allow_gui=True,
                                          force_gui=True, gui_download=lambda *_: gui)
    assert not value["complete"] and value["pending"] == []


SENT_FILE = {"data_index": "0", "datatype": 8, "file_name": "d11-big-203448.bin",
             "data_size": 20971520, "full_md5": "587a200244dd6c7cabb165348764410e"}


@pytest.mark.parametrize("damage", [None, "partial", "md5"])
def test_large_file_is_complete_only_with_full_size_and_digest(damage):
    """d11 real sample: a 20MB file sent by the bot is already 'downloaded' (msg/file/<YYYY-MM>/<name>),
    exported as exported_media/file/<md5[:8]>_<name>; a partial or different file stays pending."""
    export = {"kind": "file", "readable": True, "md5": SENT_FILE["full_md5"], "size": 20971520,
              "decoded_size": 20971520, "file_name": "587a2002_d11-big-203448.bin",
              "source_path": "xwechat_files/wxid_bot/msg/file/2026-11/d11-big-203448.bin"}
    if damage == "partial":
        export["decoded_size"] = export["size"] = 8 * 1024 * 1024
    elif damage == "md5":
        export["md5"] = "0" * 32
    pending = api.pending_attachments([SENT_FILE], {"items": [{"data_index": "0", "export": export}]})
    assert pending == ([] if damage is None else [{"data_index": "0", "datatype": 8, "kind": "file"}])


def test_original_digest_is_case_insensitive_but_explicit_zero_size_is_required():
    entry = {'data_index': 1, 'datatype': 8, 'data_size': 0, 'full_md5': 'AB' * 16}
    resources = {'items': [{'data_index': '1', 'export': {
        'kind': 'file', 'readable': True, 'size': 0, 'md5': 'ab' * 16}}]}
    assert api.pending_attachments([entry], resources) == []
    resources['items'][0]['export']['size'] = 10
    assert api.pending_attachments([entry], resources)
    resources['items'][0]['export']['md5'] = 'cd' * 16
    entry['data_size'] = None
    assert api.pending_attachments([entry], resources)  # Unknown size cannot waive digest identity.

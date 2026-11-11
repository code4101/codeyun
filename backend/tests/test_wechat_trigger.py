"""Three trigger modes shared by legacy hooks and direct chats."""
import pytest

from backend.core.messaging import wechat_trigger as t

BOT = 'wxid_bot'


def msg(text='hi', sender='wxid_a', mentions=None):
    return {'sender_id': sender, 'text': f'{sender}:\n{text}', 'mentions': mentions or []}


def quote(to, text='好的'):
    return msg(f'<msg><appmsg><title>{text}</title><type>57</type><refermsg><type>1</type>'
               f'<fromusr>1@chatroom</fromusr><chatusr>{to}</chatusr><content>原文</content></refermsg></appmsg></msg>')


def test_quote_reply_detection_group_and_private():
    assert t.quoted_sender(quote(BOT)) == BOT
    private = msg('<msg><appmsg><refermsg><fromusr>wxid_bot</fromusr><content>x</content></refermsg></appmsg></msg>')
    assert t.quoted_sender(private) == BOT
    assert t.quoted_sender(msg('普通消息')) is None


def test_mention_mode_only_at_or_quote_of_bot():
    decide = lambda e: t.decide(e, mode='mention', bot_id=BOT, aliases=['机器人'], awake_until=10 ** 12)
    assert decide(msg('问题', mentions=[BOT])) == t.TAKE
    assert decide(msg('@机器人 问题')) == t.TAKE
    assert decide(quote(BOT)) == t.TAKE
    assert decide(msg('随便聊')) == t.SKIP          # window is irrelevant in mention mode
    assert decide(quote('wxid_b')) == t.SKIP
    assert decide(msg('自己', sender=BOT, mentions=[BOT])) == t.SKIP


def test_follow_mode_judges_inside_window_and_renews():
    yes, no = (lambda e: True), (lambda e: False)
    kw = dict(mode='follow', bot_id=BOT, follow_minutes=10)
    ok, until = t.admit(msg('@x', mentions=[BOT]), awake_until=0, judge=no, now=1000, **kw)
    assert ok and until == 1000 + 600                           # mention activates the window
    ok, until2 = t.admit(msg('那第二个呢'), awake_until=until, judge=yes, now=1300, **kw)
    assert ok and until2 == 1300 + 600                          # judged yes renews
    ok, until3 = t.admit(msg('中午吃啥'), awake_until=until2, judge=no, now=1400, **kw)
    assert not ok and until3 == until2                          # judged no: skip, no renewal
    called = []
    ok, _ = t.admit(msg('过期了'), awake_until=until2, judge=lambda e: called.append(e) or True, now=until2 + 1, **kw)
    assert not ok and not called                                # outside window: model not asked
    assert t.decide(msg('@别人', mentions=['wxid_b']), mode='follow', bot_id=BOT, awake_until=10 ** 12) == t.SKIP


def test_all_mode_excludes_messages_for_others():
    decide = lambda e: t.decide(e, mode='all', bot_id=BOT)
    assert decide(msg('随便说')) == t.TAKE
    assert decide(msg('@张三 你看', mentions=['wxid_b'])) == t.SKIP
    assert decide(msg('@张三 你看')) == t.SKIP
    assert decide(quote('wxid_b')) == t.TAKE
    assert decide(quote(BOT)) == t.TAKE
    assert decide(msg('both', mentions=['wxid_b', BOT])) == t.TAKE


def test_quote_provenance_does_not_override_follow_semantics():
    e = quote('wxid_b', '你先打开真实文件看看')
    assert t.decide(e, mode='follow', bot_id=BOT, awake_until=1600, now=1300) == t.JUDGE
    assert t.decide(e, mode='follow', bot_id=BOT, awake_until=1200, now=1300) == t.SKIP
    assert t.decide({**e, 'mentions': ['wxid_b']}, mode='follow', bot_id=BOT,
                    awake_until=1600, now=1300) == t.SKIP


def test_settings_are_read_per_call_so_config_edits_apply_immediately():
    hook = {'trigger_mode': 'mention'}
    assert t.trigger_settings(hook) == ('mention', 10)
    hook.update(trigger_mode='all', follow_minutes=3)  # e.g. edited on the page, no restart
    assert t.trigger_settings(hook) == ('all', 3)
    with pytest.raises(ValueError):
        t.trigger_settings({'trigger_mode': 'default'})
    with pytest.raises(ValueError):
        t.trigger_settings({'trigger_mode': 'follow', 'follow_minutes': 0})


def test_migration_from_legacy_settings():
    assert t.migrate_hook({'chat_id': '50525321029@chatroom', 'wake_mode': 'all_members'})['trigger_mode'] == 'all'
    assert t.migrate_hook({'wake_mode': 'mentions', 'message_routing': True})['trigger_mode'] == 'mention'
    assert t.migrate_hook({'message_routing': True, 'followup_seconds': 300})['trigger_mode'] == 'follow'
    assert t.migrate_hook({'kind': 'owner_private'})['trigger_mode'] == 'all'
    assert t.migrate_hook({})['trigger_mode'] == 'mention'
    assert t.migrate_direct_chat({'wake_minutes': 6})['trigger_mode'] == 'follow'
    assert t.migrate_direct_chat({'wake_minutes': 0})['trigger_mode'] == 'mention'
    assert t.migrate_direct_chat({}, private=True)['trigger_mode'] == 'all'


@pytest.mark.parametrize('count,private,expected', [(2, False, 'all'), (3, False, 'all'), (4, False, 'follow'),
                                                    (None, False, 'follow'), (None, True, 'all'), (9, True, 'all')])
def test_default_mode_by_member_count(count, private, expected):
    assert t.default_mode(count, private=private) == expected
    assert t.auto_trigger({}, count, private=private)['trigger_mode'] == expected


def test_manual_setting_is_never_recomputed():
    manual = {'trigger_mode': 'mention', 'trigger_manual': True, 'follow_minutes': 5}
    assert t.auto_trigger(manual, 2) == {}
    assert t.auto_trigger({'trigger_mode': 'follow', 'trigger_manual': False}, 3)['trigger_mode'] == 'all'


@pytest.mark.parametrize('count,before,expected', [
    (4, 'all', {'trigger_mode': 'follow', 'trigger_manual': False}),   # grew past 3
    (3, 'follow', {'trigger_mode': 'all', 'trigger_manual': False}),   # shrank to 3
    (2, 'all', {}),                                                     # unchanged
    (None, 'follow', {}),                                               # size unknown: keep
])
def test_recompute_auto_on_member_count_change(count, before, expected):
    assert t.recompute_auto({'trigger_mode': before, 'trigger_manual': False}, count) == expected


def test_recompute_never_touches_manual_setting():
    assert t.recompute_auto({'trigger_mode': 'mention', 'trigger_manual': True}, 2) == {}
    assert t.recompute_auto({'trigger_mode': 'mention', 'trigger_manual': True}, 30) == {}

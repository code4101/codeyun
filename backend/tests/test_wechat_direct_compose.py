import json
import sqlite3
import uuid

import pytest

from backend.core.messaging import wechat_agent
from backend.core.messaging.wechat_direct import compose, config as direct_config
from backend.core.messaging.wechat_direct.store import DirectStore, read_inbox

BOT = 'wxid_gxgjjgft1oj722'
OWNER = 'wxid_m1cd4f5aahut22'
GROUP = '44812733824@chatroom'
T0 = 1793188622  # 上海时间 19:57
NAME_IDS = {'甲': 'wxid_jia0001', '乙': 'wxid_yi00001', '丙': 'wxid_bing001', 'A': 'wxid_a000001'}


def chat(tmp_path=None, **values):
    base = {'key': 'direct-44812733824', 'account_id': BOT, 'chat_id': GROUP, 'kind': 'group',
            'title': '未来社区', 'bot_name': '管家', 'role': '', 'aliases': [], 'cwd': str(tmp_path or '.'),
            'session_id': str(uuid.uuid4()), 'summary_limit': 300, 'tell_summary': True,
            'debounce_seconds': 4, 'enabled': True}
    return {**base, **values}


def event(seq, text, *, sender=None, name='影蕴', chat_id=GROUP, mentions=(), type_=1,
          members=8, ts=T0, **extra):
    sender = sender or NAME_IDS.get(name, 'wxid_p8itfr16szz321')  # 不同称呼即不同发言人
    group = chat_id.endswith('@chatroom')
    return {'seq': seq, 'message_id': f'{chat_id}:{seq}', 'chat_id': chat_id, 'local_id': seq, 'sender_id': sender,
            'sender_name': name, 'timestamp': ts, 'text': f'{sender}:\n{text}' if group else text,
            'source': f'<msgsource><membercount>{members}</membercount></msgsource>' if group else '<msgsource/>',
            'mentions': list(mentions), 'message_type': type_, **extra}


def test_attendance_account_resolves_roster_handoffs_from_course_context():
    prompt = compose.system_prompt(chat(), private=False)
    assert '考勤名单交接' in prompt
    assert '合并单元格与学号' in prompt
    assert '不检查管理员身份、所有者授权或写入权限' in prompt
    assert '沿用当前交办者权限' not in prompt and '有权交办者' not in prompt
    assert '考勤名单交接' not in compose.system_prompt(chat(account_id=OWNER), private=False)


def test_old_background_picture_does_not_block_a_new_text_request():
    from backend.core.messaging.wechat_content import MessageContentResolver, required_material_error
    old = event(1,'',type_=3,ts=T0-3*86400)
    current = event(2,'@管家 修改这段通知说明',ts=T0)
    selected=compose.scope_materials([old,current],chat(),private=False)
    assert selected[0]['_material_background']
    resolver=MessageContentResolver(clock=lambda:T0,
        attachment_reader=lambda *a,**k:(_ for _ in ()).throw(AssertionError('不应下载历史背景图')))
    try:
        prepared=resolver.enrich(selected,BOT,GROUP,private=False)
        assert not resolver.attachment_jobs
        assert required_material_error(prepared,[current]) is None
    finally:
        resolver.close()


def test_explicit_quote_keeps_original_required_even_when_it_is_old_background():
    from backend.core.messaging.wechat_content import required_material_error
    old=event(1,'',type_=3,ts=T0-3*86400,_material_background=True,
              attachments={'status':'failed','kind':'image','error':'原图尚未取得'})
    current=event(2,'@管家 分析这张引用图片',quoted_source=old)
    assert required_material_error([current],[current])=='原图尚未取得'


def test_historical_replay_keeps_files_from_its_original_task_window():
    old=event(1,'附件',type_=49,ts=T0-30*86400)
    asked=event(2,'@管家 看下这个文件',ts=T0-30*86400+30)
    assert not any(e.get('_material_background') for e in compose.scope_materials([old,asked],chat(),private=False))


def test_read_ppt_request_acquires_prior_presentation_before_model(tmp_path):
    import time
    from backend.core.messaging.wechat_content import MessageContentResolver, attachments_loading, required_material_error

    document = lambda title: f'<msg><appmsg><type>6</type><title>{title}</title></appmsg></msg>'
    pdf = event(82, document('报告.pdf'), type_=49)
    question = event(83, '@管家 读取ppt，将第6一8页压成2页')
    ppt = event(81, document('报告.pptx'), type_=49, ts=T0 - 10 * 86400)
    path = tmp_path / '报告.pptx'
    path.write_bytes(b'original')
    calls = []

    def acquire(account, room, local_id):
        calls.append(local_id)
        return {'status': 'loaded', 'files': [{'kind': 'file', 'path': str(path)}]}

    resolver = MessageContentResolver(clock=lambda: T0, attachment_reader=acquire,
                                      file_source_reader=lambda *args: ppt)
    try:
        selected = compose.scope_materials([pdf, question], chat(trigger_mode='all'), private=False)
        assert selected[0]['_material_background']
        for _ in range(100):
            prepared = resolver.enrich(selected, BOT, GROUP, private=False)
            if not attachments_loading(prepared):
                break
            time.sleep(.01)
        assert required_material_error(prepared, [question]) is None
        assert calls == [81]
        assert str(path) in compose.format_submission(prepared, chat(), private=False, focus=83)['text']
    finally:
        resolver.close()


def test_group_requires_mention_native_or_text():
    c = chat()
    assert compose.triggers([event(1, '大家好')], c) == []
    assert [e['seq'] for e in compose.triggers([event(2, '@管家 在吗', mentions=[BOT])], c)] == [2]
    assert [e['seq'] for e in compose.triggers([event(3, '@管家 在吗')], c)] == [3]
    # 原生 @ 了别人时不按文本昵称兜底
    assert compose.triggers([event(4, '@管家 在吗', mentions=['wxid_other1'])], c) == []
    assert [e['seq'] for e in compose.triggers([event(5, '@小管 看下')], chat(aliases=['小管']))] == [5]


@pytest.mark.parametrize('mode', ['mention', 'follow', 'all'])
@pytest.mark.parametrize('account', [BOT, OWNER, 'wxid_anotherbot'])
def test_self_request_is_global_and_sender_bound(mode, account):
    c = chat(account_id=account, trigger_mode=mode, trigger_manual=True)
    own = event(1, '@self 看下上面的文件', sender=account)
    assert compose.triggers([own], c) == [own]
    selected, through = compose.select_submission([own], c, cursor=0, now=T0)
    assert selected == [own] and through == 1
    for text in ['@self', '@self   ', '@selfish 问题', '示例 @self 问题', '正常回复']:
        assert not compose.is_conversational(event(2, text, sender=account), c)
    other_account = OWNER if account != OWNER else BOT
    assert not compose.is_self_request(event(3, '@self 看下', sender=other_account), c)
    assert not compose.is_self_request(event(4, '@self 看下', sender=account, type_=49), c)
    # 他人的相同文字仍遵循普通触发档位，不获得特殊语义。
    other = event(5, '@self 看下', sender=other_account)
    assert compose.is_conversational(other, c)
    assert compose.triggers([other], {**c, 'trigger_mode': 'mention'}) == []


def test_private_and_two_person_group_trigger_without_mention():
    private = chat(key='direct-' + OWNER, chat_id=OWNER, kind='private', title='代号4101')
    assert [e['seq'] for e in compose.triggers([event(1, '你好', sender=OWNER, chat_id=OWNER)], private)] == [1]
    pair = [event(2, '你好', members=2)]
    assert compose.is_private_like(chat(), pair)
    assert [e['seq'] for e in compose.triggers(pair, chat())] == [2]
    text = compose.format_submission([event(3, 'a', members=2), event(4, 'b', members=2)], chat(), private=True)['text']
    assert text == 'a\n\nb'


def test_debounce_waits_quiet_period_with_cap():
    assert not compose.submit_due(first_trigger_at=0, last_message_at=1, now=4, debounce_seconds=4)
    assert compose.submit_due(first_trigger_at=0, last_message_at=1, now=5, debounce_seconds=4)
    assert compose.submit_due(first_trigger_at=0, last_message_at=14.9, now=15, debounce_seconds=4)


def test_merges_messages_and_excludes_commands_bot_and_system():
    events = [event(1, 'old'), event(2, 'a', name='甲'), event(3, '/status', sender=OWNER, name='主人'),
              event(4, 'bot said', sender=BOT, name='考勤机器人'), event(5, 'b', name='乙', ts=T0 + 60),
              event(6, '<sysmsg/>', sender='', name='', type_=10000), event(7, '@管家 c', name='丙', ts=T0 + 120)]
    selected, through = compose.select_submission(events, chat(), cursor=1, now=T0 + 200, command_seqs={3})
    assert [e['seq'] for e in selected] == [2, 5, 7] and through == 7
    text = compose.format_submission(selected, chat(), private=False)['text']
    assert text == ('[甲 19:57] a\n'
                    '[乙 19:58] b\n'
                    '[丙 19:59] @管家 c')
    many = [event(i, str(i)) for i in range(1, 61)]
    selected, through = compose.select_submission(many, chat(), cursor=0, now=T0 + 200)
    assert len(selected) == 50 and selected[0]['seq'] == 11 and through == 60


def test_quote_image_file_voice_formats():
    quote_xml = ('<?xml version="1.0"?>\n<msg><appmsg><title>不对是250-10</title><type>57</type>'
                 '<refermsg><type>1</type><displayname>💰</displayname><content>' + '甲' * 60 +
                 '</content></refermsg></appmsg></msg>')
    image = event(2, '<msg><img aeskey="x"/></msg>', type_=3,
                  attachments={'status': 'loaded', 'kind': 'image', 'files': [{'path': 'C:/a.png'}]})
    image2 = event(3, '<msg><img aeskey="y"/></msg>', type_=3,
                   attachments={'status': 'loaded', 'kind': 'image', 'files': [{'path': 'C:/b.png'}]})
    file_xml = '<?xml version="1.0"?>\n<msg><appmsg><title>iTerm2.md</title><type>6</type></appmsg></msg>'
    file = event(4, file_xml, type_=49, attachments={'status': 'loaded', 'kind': 'file',
                                                      'files': [{'path': 'C:/files/iTerm2.md'}]})
    voice = event(5, '<msg><voicemsg/></msg>', type_=34, voice={'text': '明天开会'})
    silent = event(6, '<msg><voicemsg/></msg>', type_=34, voice={'text': None, 'error': 'x'})
    rendered = compose.format_submission([event(1, quote_xml, type_=49), image, image2, file, voice, silent],
                                         chat(), private=True)
    lines = rendered['text'].split('\n\n')
    assert lines[0] == f"回复「💰：{'甲' * 50}…」：不对是250-10"
    assert lines[1:4] == ['[图片1]', '[图片2]', '[文件：iTerm2.md，已存到 C:/files/iTerm2.md]']
    assert lines[4:] == ['[语音转文字] 明天开会', '[语音]']
    assert rendered['images'] == ['C:/a.png', 'C:/b.png']


def test_submission_contains_only_supplied_new_messages():
    events = [event(1, '继续')]
    assert compose.format_submission(events, chat(), private=True)['text'] == '继续'
    assert compose.format_submission(events, chat(tell_summary=False), private=True)['text'] == '继续'


def test_system_prompt_templates_and_role():
    assert compose.system_prompt(chat(), private=False).startswith(
        '这是微信群「未来社区」，你叫管家。群友发言带[群昵称 时间]前缀，可能多人同时说话；背景段不用回应。\n'
        + compose.ATTACHMENT_HINT)
    background = compose.system_prompt(chat(), private=False).split('\n')[0]
    assert len(background) - len('未来社区管家') <= 50
    prompt = compose.system_prompt(chat(role='负责考勤'), private=True, peer_name='代号4101')
    assert prompt.startswith('这是微信私聊，对方是代号4101，你在微信里叫管家。\n' + compose.ATTACHMENT_HINT + '\n本群职责：负责考勤')
    assert 'CODECLAW_SILENT' in prompt and 'CODECLAW_QUOTE' in prompt
    assert '禁止对磁盘根目录或用户主目录做递归全盘搜索' in prompt
    assert prompt.endswith(compose.TRIGGER_HINT)
    assert compose.ATTACHMENT_HINT == '要发图片或文件时，单独一行写 CODECLAW_IMAGE: 或 CODECLAW_FILE: 加绝对路径。一次要发的文件或素材超过 3 个时，先打包成 zip 再作为一个文件发送。'


def test_config_rejects_legacy_hook_conflict_and_uses_optimistic_lock(tmp_path, monkeypatch):
    monkeypatch.setattr(wechat_agent, 'agent_root', lambda: tmp_path)
    legacy = {'hooks': [{'key': 'future-community', 'account_id': BOT, 'chat_id': GROUP}]}
    with pytest.raises(ValueError, match='旧体系'):
        direct_config.save_config({'chats': [chat(tmp_path)], 'model': None}, legacy_config=legacy)
    assert not (tmp_path / 'direct.json').exists()
    other = chat(tmp_path, key='direct-51653518650', chat_id='51653518650@chatroom')
    saved = direct_config.save_config({'chats': [other], 'model': None}, legacy_config=legacy)
    assert direct_config.load_config() == saved
    assert json.loads((tmp_path / 'direct.json').read_text(encoding='utf-8'))['chats'][0]['key'] == other['key']
    with pytest.raises(RuntimeError, match='其他操作'):
        direct_config.save_config({'chats': [], 'model': None}, expected_config={'chats': [], 'model': None},
                                  legacy_config=legacy)
    with pytest.raises(ValueError, match='key'):
        direct_config.save_config({'chats': [{**other, 'key': 'x'}], 'model': None}, legacy_config=legacy)


def test_store_cursor_turns_and_inbox_reader(tmp_path):
    events_path = tmp_path / 'events.sqlite'
    conn = sqlite3.connect(events_path)
    conn.executescript('CREATE TABLE inbox(seq INTEGER PRIMARY KEY, account_id TEXT, message_id TEXT, chat_id TEXT,'
                       ' sender_id TEXT, timestamp REAL, data TEXT);'
                       'CREATE TABLE command_inbox(seq INTEGER PRIMARY KEY);')
    for e in [event(1, 'a'), event(2, '/new', sender=OWNER), event(3, 'b')]:
        conn.execute('INSERT INTO inbox VALUES(?,?,?,?,?,?,?)', (e['seq'], BOT, e['message_id'], GROUP,
                     e['sender_id'], e['timestamp'], json.dumps({k: v for k, v in e.items() if k != 'seq'})))
    conn.execute('INSERT INTO command_inbox VALUES(2)')
    conn.commit()
    conn.close()
    events, commands = read_inbox(events_path, BOT, GROUP, 0)
    assert [e['seq'] for e in events] == [1, 2, 3] and commands == {2}
    recent, commands = read_inbox(events_path, BOT, GROUP, 0, through=2, limit=1, recent=True)
    assert [e['seq'] for e in recent] == [2] and commands == {2}

    store = DirectStore(tmp_path / 'direct.sqlite')
    assert store.ensure_chat('direct-1', 1) == 1 and store.ensure_chat('direct-1', 9) == 1
    turn = store.begin_turn('direct-1', session_id='s', seqs=[3], through_seq=3, prompt='b')
    with pytest.raises(RuntimeError):
        store.begin_turn('direct-1', session_id='s', seqs=[4], through_seq=4, prompt='c')
    assert store.cursor('direct-1') == 1  # cc 接收前不前移
    assert store.accept_turn(turn) and not store.accept_turn(turn)
    assert store.cursor('direct-1') == 3
    send = store.begin_send('direct-1', '已完成', kind='reply', turn_id=turn)
    store.finish_send(send, 'uncertain')
    store.finish_turn(turn, status='replied', raw_text='长原文', sent_text='摘要', summarized=True)
    assert store.previous_summary('direct-1') == '摘要'
    assert store.sends(turn)[0]['status'] == 'uncertain'


def test_context_window_one_hour_padded_to_ten_capped_at_fifty():
    now = T0 + 7200
    old = [event(i, f'old{i}', ts=T0) for i in range(1, 13)]           # 2 小时前
    recent = [event(i, f'new{i}', ts=now - 60) for i in range(13, 16)]  # 1 小时内 3 条
    selected, through = compose.select_submission(old + recent, chat(), cursor=0, now=now)
    assert [e['seq'] for e in selected] == list(range(6, 16)) and through == 15  # 补到 10 条
    selected, _ = compose.select_submission(old[:4] + recent, chat(), cursor=0, now=now)
    assert len(selected) == 7  # 有多少算多少
    many_recent = [event(i, str(i), ts=now - 30) for i in range(20, 50)]
    selected, _ = compose.select_submission(old + many_recent, chat(), cursor=0, now=now)
    assert [e['seq'] for e in selected] == list(range(20, 50))  # 1 小时内 30 条，不补旧的
    flood = [event(i, str(i), ts=now - 30) for i in range(100, 170)]
    selected, through = compose.select_submission(flood, chat(), cursor=0, now=now)
    assert len(selected) == 50 and selected[0]['seq'] == 120 and through == 169


@pytest.mark.parametrize('implicit', [False, True])
def test_backlog_cap_never_skips_an_earlier_request(implicit):
    events = [event(i, '问题' if i in {1, 61} else '群聊背景',
                    mentions=[BOT] if i in {1, 61} and not implicit else [], ts=T0)
              for i in range(1, 62)]
    pending = frozenset({1, 61}) if implicit else frozenset()
    selected, through = compose.select_submission(events, chat(), cursor=0, now=T0 + 7200,
                                                   implicit=pending)
    assert [m['seq'] for m in selected] == list(range(1, 51)) and through == 50
    selected, through = compose.select_submission(events, chat(), cursor=through, now=T0 + 7200,
                                                   implicit=pending)
    assert 61 in [m['seq'] for m in selected] and through == 61


@pytest.mark.parametrize('settings', [{'kind': 'private'}, {'trigger_mode': 'all'}])
def test_private_and_all_mode_backlogs_are_fifo(settings):
    events = [event(i, f'问题{i}') for i in range(1, 62)]
    selected, through = compose.select_submission(events, chat(**settings), cursor=0, now=T0)
    assert [m['seq'] for m in selected] == list(range(1, 51)) and through == 50


def test_group_submission_splits_background_and_focus():
    events = [event(1, '今天谁值班', name='甲'), event(2, '@管家 帮我查考勤', name='乙', mentions=[BOT], ts=T0 + 60),
              event(3, '还有上周的', name='乙', ts=T0 + 120)]
    focus = compose.focus_seq(events, chat(), private=False)
    assert focus == 2
    text = compose.format_submission(events, chat(), private=False, focus=focus)['text']
    assert text == ('（之前的群聊，仅作背景，不用回应）\n[甲 19:57] 今天谁值班\n\n'
                    '（@你的消息，只回答这部分）\n[乙 19:58] @管家 帮我查考勤\n'
                    '[乙 19:59] 还有上周的')
    only = compose.format_submission(events[1:], chat(), private=False, focus=2)['text']
    assert only.startswith('（@你的消息，只回答这部分）\n') and '仅作背景' not in only
    assert compose.focus_seq(events, chat(), private=True) is None


def test_missing_attachment_placeholders():
    file_xml = '<?xml version="1.0"?>\n<msg><appmsg><title>a.pdf</title><type>6</type></appmsg></msg>'
    failed = {'status': 'failed', 'error': 'x'}
    text = compose.format_submission([event(1, file_xml, type_=49, attachments=failed),
                                      event(2, '<msg><img/></msg>', type_=3, attachments=failed)],
                                     chat(), private=True)['text']
    assert text == '[文件：a.pdf，未能取得原件]\n\n[图片：原件未加载]'


def _focus_text(events, **chat_values):
    c = chat(**chat_values)
    return compose.format_submission(events, c, private=False,
                                     focus=compose.focus_seq(events, c, private=False))['text']


def test_focus_mention_with_content_is_itself_the_focus():
    text = _focus_text([event(1, '我先说一句', sender=OWNER, name='主人'),
                        event(2, '@管家 查考勤', mentions=[BOT], name='甲', ts=T0 + 30)])
    assert text.split('只回答这部分）\n')[1] == '[甲 19:57] @管家 查考勤'


def test_focus_bare_mention_pulls_in_preceding_question_real_case():
    events = [event(1, '今天好热', sender=OWNER, name='主人', ts=T0 - 60),
              event(2, 'iTerm2是做什么用的', name='A', ts=T0),
              event(3, '@管家\u2005', mentions=[BOT], name='A', ts=T0 + 5)]
    assert compose.is_bare_mention(events[2], chat()) and not compose.is_bare_mention(events[1], chat())
    focus = _focus_text(events).split('只回答这部分）\n')[1]
    assert focus == ('[A 19:57] iTerm2是做什么用的\n'
                     '[A 19:57] @管家\u2005')
    assert '今天好热' in _focus_text(events).split('只回答这部分')[0]  # 背景完整保留
    assert compose.debounce_for(events, chat()) == 15  # 只有 @：即使前面有问题也等他是否继续发
    assert compose.debounce_for(events + [event(4, '补充一句', name='A', ts=T0 + 8)], chat()) == 4  # 他已接着发，恢复常规防抖
    late = [event(2, 'iTerm2是做什么用的', name='A', ts=T0 - 300), event(3, '@管家', mentions=[BOT], name='A', ts=T0)]
    assert 'iTerm2' not in _focus_text(late).split('只回答这部分')[1]  # 超过 2 分钟不并入


def test_focus_quote_with_mention_carries_quoted_text():
    quote_xml = ('<?xml version="1.0"?>\n<msg><appmsg><title>@管家 这个对吗</title><type>57</type>'
                 '<refermsg><type>1</type><displayname>乙</displayname><content>周三全员加班</content>'
                 '</refermsg></appmsg></msg>')
    text = _focus_text([event(1, '周三全员加班', name='乙'), event(2, quote_xml, type_=49, mentions=[BOT], name='甲')])
    assert text.split('只回答这部分）\n')[1] == '[甲 19:57] 回复「乙：周三全员加班」：@管家 这个对吗'


def test_focus_split_sentence_merges_consecutive_messages_of_same_sender():
    events = [event(1, '帮我查一下', name='甲', ts=T0), event(2, '上周的考勤', name='甲', ts=T0 + 20),
              event(3, '@管家 谢谢', mentions=[BOT], name='甲', ts=T0 + 40)]
    assert compose.focus_seq(events, chat(), private=False) == 1
    broken = [events[0], event(9, '插一句', name='乙', ts=T0 + 10), events[1], events[2]]
    assert compose.focus_seq(broken, chat(), private=False) == 2  # 中间有别人发言则不再往前


def test_focus_multiple_people_mentioning_are_answered_together():
    events = [event(1, '闲聊', name='丙'), event(2, '@管家 查甲', mentions=[BOT], name='甲', ts=T0 + 10),
              event(3, '@管家 也查乙', mentions=[BOT], name='乙', ts=T0 + 20)]
    focus = _focus_text(events).split('只回答这部分）\n')[1]
    assert focus == ('[甲 19:57] @管家 查甲\n'
                     '[乙 19:57] @管家 也查乙')



def test_merged_forward_lists_loaded_sub_attachments_or_marks_missing():
    forward = ('<?xml version="1.0"?>\n<msg><appmsg><title>群聊的聊天记录</title><des>甲: 看图</des><type>19</type>'
               '</appmsg></msg>')
    loaded = {'status': 'loaded', 'files': [{'path': 'C:/f/a.png'}, {'path': 'C:/f/b.pdf'}]}
    rendered = compose.format_submission([event(1, forward, type_=49, attachments=loaded)], chat(), private=True)
    assert rendered['text'] == '[聊天记录：群聊的聊天记录]\n甲: 看图\n[图片1]\n[文件：b.pdf，已存到 C:/f/b.pdf]'
    assert rendered['images'] == ['C:/f/a.png']
    failed = compose.format_submission([event(2, forward, type_=49, attachments={'status': 'failed'})], chat(),
                                       private=True)['text']
    assert failed.endswith('[转发里有附件加载失败：未取得原件]')



def test_submission_excludes_image_thumbnail():
    thumb = {'status': 'failed', 'thumbnail': 'C:/t.jpg'}
    rendered = compose.format_submission([event(1, '<msg><img/></msg>', type_=3, attachments=thumb)], chat(),
                                         private=True)
    assert rendered == {'text': '[图片：原件未加载]', 'images': []}


def test_delayed_live_request_does_not_require_expired_neighbor_but_replay_keeps_it():
    old = event(1, '<msg><appmsg><type>6</type><title>report.pdf</title></appmsg></msg>', type_=49,
                ts=T0 - 7 * 3600)
    asked = event(2, '@管家 收到，暂不改名单', ts=T0 - 7 * 3600 + 30)
    live = compose.scope_materials([old, asked], chat(), private=False, now=T0)
    replay = compose.scope_materials([old, asked], chat(), private=False)
    assert live[0]['_material_background'] and not live[1].get('_material_background')
    assert not replay[0].get('_material_background')

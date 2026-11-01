"""拍一拍是系统事件：可识别、可作上下文，但两条机器人接入路径都不能因它唤醒 AI。"""
from backend.core.messaging.wechat_direct import compose
from backend.core.messaging.wechat_pat import is_pat_event, pat_label, parse_pat
from backend.core.messaging.wechat_wake_policy import admit_messages, wake_messages
from backend.tests.test_wechat_agent import PlainClient, ingest, owner_event, private_service, store  # noqa: F401

PATTER, PATTED, ROOM = 'wxid_tt1jl7eokggz22', 'lly598443047', '53176639124@chatroom'
APPMSG = ('<msg><appmsg appid="" sdkver="0"><title>"太清ღ赤伶（平安）" 拍了拍 "玉清ღ潇锋" 好运连连</title>'
          '<type>62</type><patinfo><fromusername>wxid_tt1jl7eokggz22</fromusername>'
          '<chatusername>53176639124@chatroom</chatusername><pattedusername>lly598443047</pattedusername>'
          '<patsuffix>好运连连</patsuffix><patsuffixversion>2</patsuffixversion>'
          '<template>"${wxid_tt1jl7eokggz22}" 拍了拍 "${lly598443047}" 好运连连</template></patinfo></appmsg></msg>')
APPMSG_PLAIN = ('<msg><appmsg appid="" sdkver="0"><title>"A" 拍了拍 "B"</title><type>62</type><patinfo>'
                '<fromusername>wxid_a</fromusername><chatusername>wxid_b</chatusername>'
                '<pattedusername>wxid_b</pattedusername><patsuffixversion>0</patsuffixversion>'
                '<template>"${wxid_a}" 拍了拍 "${wxid_b}"</template></patinfo></appmsg></msg>')
SYSMSG = ('<sysmsg type="pat"><pat><fromusername>wxid_a</fromusername><chatusername>r@chatroom</chatusername>'
          '<pattedusername>wxid_b</pattedusername><patsuffix>的头</patsuffix>'
          '<template>"${wxid_a}" 拍了拍 "${wxid_b}" 的头</template></pat></sysmsg>')


def test_parse_appmsg_pat_with_suffix_and_group_prefix():
    pat = parse_pat(f'{PATTER}:\n{APPMSG}')
    assert pat == {'from_username': PATTER, 'patted_username': PATTED, 'chat_username': ROOM, 'suffix': '好运连连',
                   'template': f'"${{{PATTER}}}" 拍了拍 "${{{PATTED}}}" 好运连连',
                   'title': '"太清ღ赤伶（平安）" 拍了拍 "玉清ღ潇锋" 好运连连'}
    assert pat_label(pat) == '[拍一拍] 太清ღ赤伶（平安） 拍了拍 玉清ღ潇锋 好运连连'


def test_parse_appmsg_pat_without_suffix():
    pat = parse_pat(APPMSG_PLAIN)
    assert pat['suffix'] == '' and pat['patted_username'] == 'wxid_b'
    assert pat_label(pat) == '[拍一拍] A 拍了拍 B'


def test_parse_legacy_sysmsg_pat_uses_template_names():
    pat = parse_pat(SYSMSG)
    assert pat['from_username'] == 'wxid_a' and pat['suffix'] == '的头' and pat['title'] == ''
    assert pat_label(pat, {'wxid_a': '甲', 'wxid_b': '乙'}) == '[拍一拍] 甲 拍了拍 乙 的头'


def test_non_pat_returns_none():
    assert parse_pat('你好') is None
    assert parse_pat('<msg><appmsg><title>patent</title><type>5</type></appmsg></msg>') is None
    assert parse_pat('<sysmsg type="revokemsg"><revokemsg>pat</revokemsg></sysmsg>') is None
    assert parse_pat('<msg><appmsg><type>62</type>') is None
    assert not is_pat_event({'message_type': 1, 'text': APPMSG})  # 文本消息里贴的 XML 不算


# --- 直连路径（wechat_direct）：归一化 message_type=49，sender_id=拍的人 ---

BOT = 'wxid_gxgjjgft1oj722'


def direct_chat(kind='private', chat_id='wxid_friend'):
    return {'key': 'direct-x', 'account_id': BOT, 'chat_id': chat_id, 'kind': kind, 'bot_name': '管家',
            'aliases': [], 'debounce_seconds': 4}


def direct_event(seq, text, *, sender='wxid_friend', chat_id='wxid_friend', type_=49):
    return {'seq': seq, 'chat_id': chat_id, 'sender_id': sender, 'sender_name': '朋友', 'message_type': type_,
            'text': text, 'timestamp': 1793188622 + seq, 'mentions': []}


def test_direct_private_pat_never_triggers_but_renders_as_context():
    chat = direct_chat()
    pat = direct_event(1, APPMSG_PLAIN)
    assert not compose.is_conversational(pat, chat)
    assert compose.triggers([pat], chat) == []
    assert compose.select_submission([pat], chat, cursor=0, now=1793188700) == ([], 1)
    assert compose.render_event(pat, []) == '[拍一拍] A 拍了拍 B'
    question = direct_event(2, '在吗', type_=1)
    assert [e['seq'] for e in compose.triggers([pat, question], chat)] == [2]


def test_direct_group_all_mode_pat_never_triggers(monkeypatch):
    from backend.core.messaging import wechat_trigger
    monkeypatch.setattr(wechat_trigger, 'trigger_settings', lambda _chat: ('all', 0))
    chat = direct_chat('group', ROOM)
    pat = direct_event(1, f'{PATTER}:\n{APPMSG}', sender=PATTER, chat_id=ROOM)
    assert compose.triggers([pat], chat) == []


# --- 旧版 agent 路径（wechat_agent + wechat_wake_policy）：同一 inbox 事件，message_type=49 ---

def test_wake_policy_ignores_pat_in_all_and_follow_modes(monkeypatch):
    from backend.core.messaging import wechat_trigger
    hook = {'account_id': BOT, 'chat_id': ROOM, 'mention_aliases': ['管家']}
    pat = {'sender_id': PATTER, 'chat_id': ROOM, 'message_type': 49, 'text': APPMSG, 'mentions': []}
    monkeypatch.setattr(wechat_trigger, 'trigger_settings', lambda _hook: ('all', 0))
    assert wake_messages([pat], hook) == [] and not admit_messages([pat], hook, {})
    assert wake_messages([pat], {**hook, 'kind': 'owner_private'}) == []
    monkeypatch.setattr(wechat_trigger, 'trigger_settings', lambda _hook: ('follow', 5))
    assert not admit_messages([pat], hook, {'awake_until': 9e12})
    legacy = {**pat, 'message_type': 10002, 'text': SYSMSG}
    assert not admit_messages([legacy], hook, {'awake_until': 9e12})


def test_owner_private_pat_is_consumed_without_ai_turn(store):  # noqa: F811
    svc, hook = private_service(store)
    ingest(store, owner_event(1, APPMSG_PLAIN, message_type=49))
    client = PlainClient()
    assert not svc.process_hook(hook, client)
    assert client.prompts == [] and store.hook('owner')['consumed_seq'] == 1


def test_owner_private_pat_stays_as_labelled_context(store):  # noqa: F811
    svc, hook = private_service(store)
    ingest(store, owner_event(1, APPMSG_PLAIN, message_type=49), owner_event(2, '帮我查一下'))
    client = PlainClient()
    assert svc.process_hook(hook, client)
    assert '[拍一拍] A 拍了拍 B' in client.prompts[0] and '<patinfo>' not in client.prompts[0]

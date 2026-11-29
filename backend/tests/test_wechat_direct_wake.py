"""跟聊档：点名后 follow_minutes 内由 qwen（替身）判断是否对机器人说话；三种交互重新计满；硬规则不调 qwen。"""
import pytest

from backend.core.messaging.wechat_direct import commands, config as direct_config, wake
from backend.tests.test_wechat_direct_worker import BOT, OWNER, FakeRelay, build, make_chat

T0 = 1793250000.0


class Judge:
    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def __call__(self, system, user, *, timeout):
        self.calls.append(user)
        answer = self.answers.pop(0) if self.answers else '否'
        if isinstance(answer, Exception):
            raise answer
        return answer


def setup(tmp_path, judge, *replies, **chat_values):
    chat_values = {'trigger_mode': 'follow', 'follow_minutes': 6, **chat_values}
    relay = FakeRelay(*[{'status': 'ok', 'text': r} for r in replies] or [{'status': 'ok', 'text': '好'}])
    worker, inbox, clock, store, sent, _, chat = build(
        tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0, **chat_values), wake_judge=judge)
    worker.clock = lambda: T0  # 发出回复的时刻也固定，便于验证计满
    worker.read_turn_inputs = lambda key, turn_id: [e for e in inbox.events if e['seq'] in store.turn(turn_id)['seqs']]
    return worker, inbox, relay, store, sent, chat


def say(inbox, text, at, **kw):
    seq = inbox.add(text, **kw)
    inbox.events[-1]['timestamp'] = at
    return seq


def test_at_wakes_and_qwen_yes_is_submitted_like_a_mention(tmp_path):
    judge = Judge('是')
    worker, inbox, relay, store, sent, chat = setup(tmp_path, judge, '一', '二')
    say(inbox, '@管家 帮我查考勤', T0, mention=True, name='甲')
    assert worker.step() == 'replied' and judge.calls == []  # 真 @ 不调 qwen
    say(inbox, '那上周的呢', T0 + 60, name='甲')
    assert worker.step() == 'replied'
    prompt = judge.calls[0]
    assert '机器人叫「管家」' in prompt and '机器人上一条回复：一' in prompt and '新消息：\n那上周的呢' in prompt
    assert relay.calls[1]['text'].split('只回答这部分）\n')[1].split('\n\n')[0].endswith('那上周的呢')  # 进 focus 段
    assert sent == ['一', '二']


def test_follow_keeps_bare_image_in_engineering_until_text_activates_it(tmp_path):
    judge = Judge('是')
    worker, inbox, relay, *_ = setup(tmp_path, judge, '一', '二')
    original = tmp_path / 'image.jpg'
    original.write_bytes(b'original')
    checks = []

    def enrich(events, *_, **kwargs):
        result = []
        for event in events:
            if event['message_type'] == 3:
                checks.append(event['seq'])
                event = {**event, 'attachments': {'status': 'loaded' if original.is_file() else 'loading',
                    'kind': 'image', 'files': [{'path': str(original), 'variant': 'standard'}]}}
            result.append(event)
        return result

    worker.enrich = enrich
    say(inbox, '@管家 麻烦帮忙', T0, mention=True)
    assert worker.step() == 'replied'
    picture = say(inbox, '<msg><img/></msg>', T0 + 1)
    inbox.events[-1]['message_type'] = 3
    assert worker.step() == 'idle' and checks == judge.calls == []
    say(inbox, '帮我看看刚发的截图', T0 + 2)
    assert worker.step() == 'replied' and checks == [picture]
    assert len(judge.calls) == 1 and '[图片' not in judge.calls[0]
    assert relay.calls[-1]['images'] == [str(original)]


def test_long_running_task_keeps_participant_quote_and_refreshes_after_delivery(tmp_path):
    judge = Judge('是')
    worker, inbox, relay, store, sent, chat = setup(tmp_path, judge, '旧草稿', '统一结果', '继续回复')
    say(inbox, '@管家 处理一下', T0, mention=True)
    def during():
        if len(relay.calls) != 1:
            return
        worker.clock = lambda: T0 + 600  # 已超过最初的六分钟跟随窗口。
        say(inbox, '<msg><appmsg><type>57</type><title>这个还要继续处理</title>'
            '<refermsg><type>1</type><displayname>童浩</displayname><content>原始资料</content>'
            '</refermsg></appmsg></msg>', T0 + 600)
        inbox.events[-1]['message_type'] = 49
    relay.during = during
    assert worker.step() == 'replied'
    assert judge.calls == []  # 当前任务参与者的补充直接进入同一任务。
    assert sent == ['统一结果'] and len(relay.calls) == 2
    assert '这个还要继续处理' in relay.calls[1]['text'] and '童浩' in relay.calls[1]['text']
    assert store.latest_turn(chat['key'])['request_seqs'] == [1, 2]
    assert worker.wake.until == T0 + 600 + 360  # 从真正交付时重新计时。
    say(inbox, '我也问下结果', T0 + 610, sender='wxid_other_member')
    assert worker.step() == 'replied' and len(judge.calls) == 1
    assert sent == ['统一结果', '继续回复']


def test_qwen_no_stays_background_for_next_mention(tmp_path):
    judge = Judge('否')
    worker, inbox, relay, *_ = setup(tmp_path, judge, '一', '二')
    say(inbox, '@管家 在吗', T0, mention=True)
    worker.step()
    say(inbox, '我去吃饭了', T0 + 30, name='乙', sender='wxid_yi00001')
    assert worker.step() == 'idle' and len(judge.calls) == 1 and len(relay.calls) == 1
    assert worker.step() == 'idle' and len(judge.calls) == 1  # 每条只判一次
    say(inbox, '@管家 还在吗', T0 + 40, mention=True)
    worker.step()
    background, focus = relay.calls[1]['text'].split('（@你的消息，只回答这部分）')
    assert '我去吃饭了' in background and '还在吗' in focus


def test_first_mention_survives_more_than_fifty_later_background_messages(tmp_path):
    worker, inbox, relay, store, sent, chat = setup(tmp_path, Judge(), '首问答案', '后问答案')
    say(inbox, '@管家 第一问', T0, mention=True)
    for n in range(60):
        say(inbox, f'普通群聊 {n}', T0 + n + 1, sender='wxid_other_member')
    assert worker.step() == 'replied'
    assert sent == ['首问答案'] and len(relay.calls) == 1
    assert store.latest_turn(chat['key'])['request_seqs'] == [1]
    assert store.cursor(chat['key']) == 50
    say(inbox, '@管家 下一问', T0 + 70, mention=True)
    assert worker.step() == 'replied'
    assert sent == ['首问答案', '后问答案']
    assert store.latest_turn(chat['key'])['request_seqs'] == [62]
    assert store.cursor(chat['key']) == 62


def test_wake_expires_and_three_interactions_refresh(tmp_path):
    judge = Judge('是', '否')
    worker, inbox, relay, *_ = setup(tmp_path, judge, '一', '二', '三')
    say(inbox, '@管家 在吗', T0 - 600, mention=True)  # 真 @：唤醒到 T0-600+360
    worker.clock = lambda: T0 - 590  # 回复在 T0-590 发出：重新计满到 T0-230
    worker.step()
    assert worker.wake.until == T0 - 590 + 360
    say(inbox, '那个呢', T0 - 300, name='甲')  # 唤醒期内，qwen 判是：计满到 T0+60
    worker.clock = lambda: T0 - 400  # 让本轮回复的计满不超过 qwen 计满，单独验证 qwen 的效果
    worker.step()
    assert worker.wake.until == T0 - 300 + 360 and len(judge.calls) == 1
    say(inbox, '随便说说', T0 + 120, name='乙', sender='wxid_yi00001')  # 已过期：不调 qwen
    assert worker.step() == 'idle' and len(judge.calls) == 1
    worker.touch_wake(T0 + 100)  # /btw 回复也计满
    say(inbox, '再问一句', T0 + 130, name='甲')
    worker.step()
    assert len(judge.calls) == 2


def test_hard_rules_skip_qwen(tmp_path):
    judge = Judge()
    worker, inbox, relay, *_ = setup(tmp_path, judge)
    say(inbox, '@管家 在吗', T0, mention=True)
    worker.step()
    seq = say(inbox, '@张三 你看下', T0 + 10)
    inbox.events[-1]['mentions'] = ['wxid_zhangsan1']  # 原生 @ 了别人
    say(inbox, '我是机器人自己', T0 + 11, sender=BOT)
    say(inbox, '/status', T0 + 12, sender=OWNER, command=True)
    say(inbox, '/btw 顺便问下', T0 + 13, command=True)
    assert worker.step() == 'idle' and judge.calls == [] and worker.judged[seq] is False


@pytest.mark.parametrize('answer, expected', [('是', 'replied'), ('否', 'idle')])
def test_quote_of_other_member_enters_follow_judgement(tmp_path, answer, expected):
    judge = Judge(answer)
    worker, inbox, relay, *_ = setup(tmp_path, judge, '已回复', '已跟进')
    say(inbox, '@管家 看一下', T0, mention=True)
    assert worker.step() == 'replied'
    xml = ('<msg><appmsg><type>57</type><title>你要先打开真实的html先看看，你不触发下载文件的啊？</title>'
           '<refermsg><type>49</type><chatusr>wxid_other</chatusr>'
           '<displayname>童浩</displayname><content>聊天记录中的文件</content></refermsg></appmsg></msg>')
    say(inbox, xml, T0 + 40)
    inbox.events[-1]['message_type'] = 49
    assert worker.step() == expected
    assert len(judge.calls) == 1
    assert '先打开真实的html' in judge.calls[0] and '童浩' in judge.calls[0]
    assert len(relay.calls) == (2 if answer == '是' else 1)


def test_two_person_group_never_calls_qwen(tmp_path):
    judge = Judge()
    worker, inbox, relay, *_ = setup(tmp_path, judge, '一', '二')
    say(inbox, '你好', T0)
    say(inbox, '再问一句', T0 + 5)
    for event in inbox.events:
        event['source'] = '<msgsource><membercount>2</membercount></msgsource>'  # 两人群：按私聊处理
    assert worker.step() == 'replied' and judge.calls == []
    assert worker.wake_status(worker.load_chat(worker.key)) is None  # /status 不显示唤醒行


def test_qwen_error_timeout_or_garbage_remains_undecided():
    for answer in [TimeoutError('15s'), RuntimeError('ollama down'), '不是', 'yes', '']:
        assert wake.ask(Judge(answer), bot_name='管家', last_reply='', recent=[], message='x') is None, answer
    assert wake.ask(Judge('  否'), bot_name='管家', last_reply='', recent=[], message='x') is False
    assert wake.ask(Judge('是的，他在问你'), bot_name='管家', last_reply='', recent=[], message='x') is True
    judge = Judge('是')
    wake.ask(judge, bot_name='管家', last_reply='长' * 500, recent=[f'第{i}条' for i in range(9)], message='x')
    assert '长' * 201 not in judge.calls[0] and '第3条' not in judge.calls[0] and '第4条' in judge.calls[0]


def test_failed_wake_judgment_retries_without_losing_followup(tmp_path):
    judge = Judge(TimeoutError('offline'), '是')
    worker, inbox, relay, store, sent, chat = setup(tmp_path, judge, '一', '二')
    say(inbox, '@管家 在吗', T0, mention=True)
    assert worker.step() == 'replied'
    seq = say(inbox, '你还没有读取刚才那个文件啊', T0 + 10)
    assert worker.step() == 'idle' and seq not in worker.judged
    assert worker.step() == 'idle' and len(judge.calls) == 1
    worker.monotonic.now += wake.WAKE_RETRY_SECONDS + 1
    assert worker.step() == 'replied' and sent == ['一', '二']
    assert worker.judged[seq] is True and len(judge.calls) == 2


def test_judge_outage_does_not_timeout_once_per_backlog_message(tmp_path):
    judge = Judge(TimeoutError('offline'))
    worker, inbox, relay, store, sent, chat = setup(tmp_path, judge, '一', '二')
    say(inbox, '@管家 在吗', T0, mention=True)
    assert worker.step() == 'replied'
    for n in range(5):
        say(inbox, f'追问 {n}', T0 + 10 + n)
    assert worker.step() == 'idle' and len(judge.calls) == 1
    live = worker.runtime_status()
    assert live['phase'] == 'judging' and '5 条候选消息' in live['latest']
    lines = commands.status_lines(chat, store.latest_turn(chat['key']), live, now=T0)
    assert any('等待重试' in line for line in lines)
    # A hard mention continues to work during judge backoff.
    say(inbox, '@管家 明确的新请求', T0 + 20, mention=True)
    assert worker.step() == 'replied' and len(judge.calls) == 1


def test_mention_mode_disables_window_and_config_validation(tmp_path, monkeypatch):
    judge = Judge('是')
    worker, inbox, relay, *_ = setup(tmp_path, judge, '一', trigger_mode='mention', trigger_manual=True)
    say(inbox, '@管家 在吗', T0, mention=True)
    worker.step()
    say(inbox, '那个呢', T0 + 10)
    assert worker.step() == 'idle' and judge.calls == []
    assert worker.wake_status(worker.load_chat(worker.key)) == {'enabled': False}
    from backend.core.messaging import wechat_agent
    monkeypatch.setattr(wechat_agent, 'agent_root', lambda: tmp_path)
    base = make_chat(tmp_path)
    saved = direct_config.save_config({'chats': [{**base, 'wake_minutes': 6}], 'model': None},
                                      legacy_config={'hooks': []})['chats'][0]
    assert (saved['trigger_mode'], saved['follow_minutes']) == ('follow', 10) and 'wake_minutes' not in saved
    for bad in (0, -1, 1.5, True, '6'):
        with pytest.raises(ValueError, match='follow_minutes'):
            direct_config.save_config({'chats': [{**base, 'trigger_mode': 'follow', 'follow_minutes': bad}],
                                       'model': None}, legacy_config={'hooks': []})
    with pytest.raises(ValueError, match='trigger_mode'):
        direct_config.save_config({'chats': [{**base, 'trigger_mode': 'default'}], 'model': None},
                                  legacy_config={'hooks': []})


def test_status_lines_for_wake():
    chat = {'title': 'g', 'enabled': True, 'agent': 'cc', 'cwd': 'C:/w'}
    render = lambda w: commands.status_lines(chat, None, None, now=0, wake=w)
    assert render({'enabled': True, 'remaining_minutes': 4})[3] == '唤醒中，还剩 4 分钟'
    assert render({'enabled': True, 'remaining_minutes': 0})[3] == '未唤醒（@ 唤醒）'
    assert render({'enabled': False})[3] == '唤醒已关闭'
    assert not any('唤醒' in line for line in render(None))  # 私聊、两人群不显示
    state = wake.WakeState()
    state.touch(100, 6)
    assert state.status(100 + 125, 6) == {'enabled': True, 'remaining_minutes': 4}
    assert state.status(100 + 400, 6) == {'enabled': True, 'remaining_minutes': 0}


def test_recent_five_reach_back_across_cursor_include_bot_and_skip_commands(tmp_path):
    judge = Judge('否')
    worker, inbox, relay, store, sent, chat = setup(tmp_path, judge, '待办：整理素材、写周报、对账')
    for i, text in enumerate(['早', '今天开会吗', '十点开']):
        say(inbox, text, T0 - 100 + i, name='乙', sender='wxid_yi00001')
    say(inbox, '@管家 列一下本周三个待办', T0, mention=True, name='甲')
    assert worker.step() == 'replied'  # 前 4 条已提交，游标越过它们
    say(inbox, '待办：整理素材、写周报、对账', T0 + 1, sender=BOT, name='管家')  # 机器人回复（与上一条回复重复）
    say(inbox, '机器人自己的另一句', T0 + 2, sender=BOT, name='管家')
    say(inbox, '/status', T0 + 3, sender=OWNER, command=True)
    say(inbox, '那第二个呢', T0 + 4, name='甲')
    worker.step()
    prompt = judge.calls[0]
    recent = prompt.split('最近的群聊：\n')[1].split('\n\n新消息')[0].split('\n')
    assert recent == ['乙：早', '乙：今天开会吗', '乙：十点开', '甲：@管家 列一下本周三个待办', '管家：机器人自己的另一句']
    assert len(recent) == 5  # 去掉与上一条回复重复的机器人消息后，仍取满 5 条
    assert '/status' not in prompt and '机器人上一条回复：待办：整理素材、写周报、对账' in prompt


def test_prompt_is_short_and_deterministic_settings():
    assert len(wake.WAKE_SYSTEM) <= 120
    assert '接梗调侃' in wake.WAKE_SYSTEM and '群友互聊判否' in wake.WAKE_SYSTEM

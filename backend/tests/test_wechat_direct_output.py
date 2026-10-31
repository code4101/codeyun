from backend.core.messaging.wechat_direct import output

RAW = ('已修复 C:\\home\\proj\\app.py 的登录问题，共改动 128 行，见 https://example.com/pr/42。'
       '测试 test_login.py 全部通过。' + '细节说明。' * 80)


def stub(text=None, exc=None):
    calls = []

    def summarize(system, user, *, timeout):
        calls.append((system, user, timeout))
        if exc:
            raise exc
        return text
    summarize.calls = calls
    return summarize


def test_short_reply_is_rewritten_by_qwen_with_short_timeout():
    fake = stub('改好了，你再试一下 a.py')
    result = output.render_reply('**已修改** `a.py`，请重试。', limit=300, question='q', summarize=fake)
    assert result == {'mode': 'rewrite', 'text': '改好了，你再试一下 a.py', 'reason': ''}
    system, user, timeout = fake.calls[0]
    assert system == output.REWRITE_SYSTEM and timeout == 5 and '已修改 a.py，请重试。' in user


def test_short_rewrite_falls_back_to_plain_raw_on_failure_or_invention():
    raw = '**已修改** `a.py`，共 128 行。'
    plain = '已修改 a.py，共 128 行。'
    for fake in (stub(exc=TimeoutError('5s')), stub(''), stub('改好了'),        # 超时、空、丢了事实
                 stub('已修改 a.py 和 b.py，共 128 行。'),                       # 编造文件名
                 stub('已修改 a.py，共 128 行。' + '另外顺便说明一下其它情况。' * 4)):  # 改写比原文长太多
        result = output.render_reply(raw, limit=300, question='q', summarize=fake)
        assert result['mode'] == 'raw' and result['text'] == plain and result['reason']


def test_rewrite_can_be_turned_off_per_chat():
    fake = stub('x')
    assert output.render_reply('  **好的**  ', limit=300, question='q', summarize=fake, rewrite=False) ==         {'mode': 'raw', 'text': '好的', 'reason': ''}
    long = output.render_reply(RAW, limit=300, question='q', summarize=fake, rewrite=False)
    assert long['mode'] == 'truncated' and long['text'] == output.plain_text(RAW)[:300] + '…'
    assert fake.calls == []


def test_summary_passes_checks_and_gets_suffix():
    fake = stub('登录问题已修好，改了 128 行，测试都通过了。')
    result = output.render_reply(RAW, limit=300, question='修一下登录', summarize=fake)
    assert result['mode'] == 'summary' and result['text'] == '登录问题已修好，改了 128 行，测试都通过了。'
    assert '/full' not in result['text']  # 末尾不加附注
    system, user, timeout = fake.calls[0]
    assert '不超过 300 字' in system and '路径、命令、文件名、链接、细碎数字一般省略' in system and timeout == 5
    assert user.startswith('对方的提问：\n修一下登录\n\n助手回复原文：\n')


def test_invented_tokens_or_missing_failure_fall_back_to_truncation():
    for invented in ['改了 C:\\home\\proj\\other.py', '见 https://example.com/pr/43', '改了 129 行', '看 notes.md']:
        result = output.render_reply(RAW, limit=300, question='q', summarize=stub(invented))
        assert result['mode'] == 'truncated' and '原文没有' in result['reason'], invented
        assert result['text'] == RAW[:300] + '…'
    raw = '部署失败，未验证回滚。' + '说明' * 200
    assert output.render_reply(raw, limit=300, question='q', summarize=stub('部署完成了'))['mode'] == 'truncated'
    assert output.render_reply(raw, limit=300, question='q', summarize=stub('部署失败了'))['mode'] == 'summary'


def test_qwen_error_timeout_or_overlong_falls_back():
    assert output.render_reply(RAW, limit=300, question='q', summarize=stub(exc=TimeoutError('30s')))['mode'] == \
        'truncated'
    assert output.render_reply(RAW, limit=300, question='q', summarize=stub('长' * 301))['mode'] == 'summary'
    assert output.render_reply(RAW, limit=300, question='q', summarize=stub(''))['mode'] == 'truncated'


def test_full_parts_split_at_800():
    parts = output.full_parts('段落。' * 600)
    assert len(parts) > 1 and all(len(p) <= 800 for p in parts) and ''.join(parts).replace('\n', '') == '段落。' * 600


def test_summary_over_one_and_half_limit_is_cut_at_sentence_boundary():
    long_summary = '登录问题已修好。' * 30 + '最后一句没有句号'
    result = output.render_reply(RAW, limit=100, question='q', summarize=stub(long_summary))
    body = result['text']
    assert result['mode'] == 'summary' and body.endswith('。…') and len(body) <= 150
    assert output.fit_summary('长' * 140, 100) == '长' * 140
    assert output.fit_summary('长' * 200, 100) == '长' * 149 + '…'  # 没有句子边界时硬切


def test_plain_text_strips_markdown():
    text = output.plain_text('\n'.join([
        '# 标题', '## 二级标题', '这是**粗体**和__强调 文字__。', '- 第一项', '* 第二项', '  - 嵌套项',
        '运行 `uv run pytest` 即可', '见[文档](https://example.com/a_b)', '| 名称 | 值 |', '|---|---|',
        '| a | 1 |', '---', '```bash', '# 注释保留', '- 代码里的横线保留', 'echo **kept**', '```']))
    assert text.split('\n') == [
        '标题', '二级标题', '这是粗体和强调 文字。', '• 第一项', '• 第二项', '  • 嵌套项', '运行 uv run pytest 即可',
        '见文档 https://example.com/a_b', '名称　值', 'a　1', '# 注释保留', '- 代码里的横线保留', 'echo **kept**']


def test_plain_text_does_not_hurt_paths_commands_or_globs():
    for line in ['C:\\Users\\kzche\\a_b.py', 'claude -p --resume abc --fork-session', 'rm *.pyc 和 ls src/*/test_*.py',
                 '调用 __init__.py 里的 __main__', 'f(*args, **kwargs)', 'dir | findstr foo', '#123 号问题',
                 '1. 第一步', 'a*b*c', 'x__y__z']:
        assert output.plain_text(line) == line, line


def test_all_direct_replies_are_plain_text():
    short = output.render_reply('**好了**，见 `a.py`', limit=300, question='q', summarize=stub('x'))
    assert short['mode'] == 'raw' and short['text'] == '好了，见 a.py'  # 改写丢了 a.py：回退原文
    long_md = '## 结论\n' + '已修复 a.py 的问题。' * 60
    summary = output.render_reply(long_md, limit=100, question='q', summarize=stub('**已修复** a.py 的问题。'))
    assert summary['text'] == '已修复 a.py 的问题。'
    truncated = output.render_reply(long_md, limit=100, question='q', summarize=stub('改了 b.py'))
    assert truncated['mode'] == 'truncated' and not truncated['text'].startswith('#')
    assert output.full_parts('# 标题\n**正文**') == ['标题\n正文']


def test_courtesy_sentences_are_removed_not_truncated():
    raw = 'iTerm2 是 macOS 上的终端软件，支持分屏和 tmux 集成。' * 20
    for extra in ['如果你需要安装或进一步操作，请告诉我。', '希望对你有帮助！', '如有问题随时找我。']:
        result = output.render_reply(raw, limit=100, question='q',
                                     summarize=stub('iTerm2 是 Mac 上的终端软件，支持分屏。' + extra))
        assert result['mode'] == 'summary', extra
        assert result['text'] == 'iTerm2 是 Mac 上的终端软件，支持分屏。', extra
    for lead in ['好的，', '以下是摘要：', '希望这些信息对你有帮助。']:
        result = output.render_reply(raw, limit=100, question='q', summarize=stub(lead + 'iTerm2 是终端软件。'))
        assert result['text'] == 'iTerm2 是终端软件。', lead
    # 原文里本来就有的同类句子不删
    kept = '部署完成。如有问题随时找我。' + '细节。' * 100
    assert output.strip_courtesy('部署完成。如有问题随时找我。', kept) == '部署完成。如有问题随时找我。'
    # 只有客套话：删空后按核对不过退回截断
    assert output.render_reply(raw, limit=100, question='q', summarize=stub('好的，希望对你有帮助！'))['mode'] == \
        'truncated'



GREAT_WALL = ('长城起源于春秋战国，诸侯国修筑城墙互相防御。秦始皇统一六国后，派蒙恬北击匈奴，连接和增筑原有防线。'
              '汉代长城向西延伸到河西走廊，保护丝绸之路。明代广泛使用砖石，修筑九边重镇和敌台。'
              '清代以后长城的军事地位下降，1987 年列入世界遗产名录，成为文化遗产。' * 3)


def test_prompt_forbids_additions_and_openers():
    system = output.SUMMARY_SYSTEM.format(limit=300)
    assert '只对原文做删减和改写，不添加原文没有的内容' in system
    assert '不写开场白和结束语' in system and '第一句就讲结论' in system


def test_opening_and_closing_template_sentences_are_removed():
    summary = ('已按要求为你整理了关于长城历史的内容，重点涵盖春秋战国至清代的发展脉络。主要内容如下：\n'
               '1. 秦代连接防线。\n2. 明代修筑敌台。\n全文已整理完毕，可随时发给你查看或阅读。')
    assert output.strip_courtesy(summary, GREAT_WALL) == '1. 秦代连接防线。\n2. 明代修筑敌台。'
    for tail in ['如需更多细节可以告诉我。', '可以随时查看全文。', '以上内容已总结完毕。']:
        cleaned = output.strip_courtesy('秦代连接防线。' + tail, GREAT_WALL)
        assert cleaned == '秦代连接防线。', tail
    # 原文里的「如下：」句子不误删
    raw = '原因如下：\n一是网络。' * 30
    assert output.strip_courtesy('原因如下：\n一是网络。', raw) == '原因如下：\n一是网络。'
    result = output.render_reply(GREAT_WALL, limit=100, question='介绍长城',
                                 summarize=stub('好的，以下是整理后的要点：\n秦始皇连接防线，明代修筑敌台。\n如需全文可随时告诉我。'))
    assert result == {'mode': 'summary', 'text': '秦始皇连接防线，明代修筑敌台。', 'reason': ''}


def test_novel_noun_check_is_conservative():
    normal = '秦始皇连接防线，汉代向西延伸保护丝绸之路，明代用砖石修敌台，清代以后成为文化遗产与旅游景点。'
    novel, total = output.novel_nouns(normal, GREAT_WALL)
    assert '旅游景点' in novel and len(novel) < output.NOVEL_NOUN_MIN  # 单个新名词不退回
    assert output.render_reply(GREAT_WALL, limit=100, question='q', summarize=stub(normal))['mode'] == 'summary'
    invented = ('长城如今是旅游景点、度假胜地和网红打卡地，门票收入可观，周边酒店和缆车生意兴隆，'
                '秦始皇连接防线，明代修敌台。')
    result = output.render_reply(GREAT_WALL, limit=100, question='q', summarize=stub(invented))
    assert result['mode'] == 'truncated' and '原文没有的说法' in result['reason']
    # 提问里出现过的词不算编造
    assert output.novel_nouns('长城门票', GREAT_WALL + '长城门票多少钱')[0] == []

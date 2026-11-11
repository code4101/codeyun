"""直连 /status 的业务文案：状态中文、续流附加行、进展翻译；不含会话 id、计数和原始 JSON。"""
import re

from backend.core.messaging.wechat_direct.commands import failure_reason, status_lines
from backend.core.messaging.wechat_direct.worker import progress_text

CHAT = {'title': 'skilldep', 'enabled': True, 'agent': 'cc', 'cwd': r'C:\home\chenkunze\slns\codeyun',
        'session_id': '80a40207-1111-2222-3333-444455556666', 'role': '负责素材入库'}
T = 1793243040.0  # 10-29 11:04（上海）


def live(**values):
    return {'elapsed_seconds': 75, 'idle_seconds': 20, 'relays': 0, 'generation': 0,
            'latest': '正在运行命令 uv run python -m backend.core.skilldep', **values}


def render(latest=None, running=None, chat=CHAT):
    return '\n'.join(status_lines(chat, latest, running, now=T))


def assert_business_only(text):
    assert '80a40207' not in text and '职责' not in text and '/3' not in text and '第 ' not in text
    assert '{' not in text and '"' not in text and not re.search(r'续流 \d', text)


def test_processing_status_with_progress():
    text = render(running=live())
    assert text.split('\n') == ['直连机器人：skilldep（已启用）', '智能体：cc', r'工作目录：C:\home\chenkunze\slns\codeyun',
                                '状态：处理中，已跑 1 分钟，0 分钟前还有动静',
                                '最新进展：正在运行命令 uv run python -m backend.core.skilldep']
    assert_business_only(text)


def test_preparing_originals_is_visible_before_model_turn_starts():
    text = render(running={'phase': 'preparing', 'elapsed_seconds': 75})
    assert text.endswith('状态：正在准备附件原件，已等待 1 分钟')
    assert_business_only(text)


def test_relay_lines_only_when_relay_happened():
    assert '续流' not in render(running=live()) and '换新会话' not in render(running=live())
    relaying = render(running=live(relays=2))
    assert '接口不稳定，正在续流' in relaying and '换新会话' not in relaying
    handed = render(running=live(generation=1))
    assert '换新会话' not in handed and '正在续流' not in handed
    for text in (relaying, handed, render(running=live(relays=1, generation=2))):
        assert_business_only(text)


def test_finished_states():
    replied = {'status': 'replied', 'started': T - 120, 'finished': T}
    assert render(replied).endswith('状态：空闲，上次回复 10-29 11:04')
    assert render(None).endswith('状态：空闲，还没有回复过')
    stopped = {'status': 'interrupted', 'started': T - 60, 'finished': T}
    assert render(stopped).endswith('状态：已停止（10-29 11:04）')
    failed = {'status': 'failed', 'started': T - 60, 'finished': T,
              'error': 'API Error: 502 status code (no body)'}
    assert render(failed).endswith('状态：失败（10-29 11:04），接口持续不稳定，原会话重试未成功')
    uncertain = {'status': 'failed', 'started': T, 'finished': T, 'error': '发送结果不确定，未自动重发'}
    assert render(uncertain).endswith('状态：已完成（10-29 11:04），但回复可能没发出去，没有自动重发')
    cx = render(replied, chat={**CHAT, 'agent': 'cx', 'enabled': False})
    assert cx.startswith('直连机器人：skilldep（已关闭）\n智能体：cx')
    for text in (render(replied), render(failed), render(stopped), cx):
        assert_business_only(text)


def test_failure_reasons_are_plain_words():
    assert failure_reason('Invalid API key · Please run /login') == '智能体登录或授权失效'
    assert failure_reason('usage limit reached') == '智能体额度用完了'
    assert failure_reason('stalled: no events for 900s') == '长时间没有动静，已自动停止'
    assert failure_reason('reconnecting over 300s: Reconnecting... waiting for network') == \
        '接口持续不稳定，原会话重试未成功'
    assert failure_reason('weird') == '处理出错'


def test_material_failure_has_actionable_reason_and_task_recovery_command():
    assert failure_reason('SetCursorPos failed') == '微信桌面操作失败'
    assert failure_reason('附件原件路径不可读取') == '原消息或附件未准备好'
    assert failure_reason('resource_busy') == '桌面正被其他任务占用'
    text = render({'id': 42, 'status': 'failed', 'finished': T, 'request_seqs': [5],
                   'error': '附件原件路径不可读取'})
    assert '原消息或附件未准备好' in text and '任务 42；主人可用 /retry 重试' in text


def test_cx_progress_translation():
    def item(kind, **fields):
        return {'type': 'item.started', 'item': {'id': 'i', 'type': kind, **fields}}
    assert progress_text(item('command_execution', command='uv run pytest backend/tests')) == \
        '正在运行命令 uv run pytest backend/tests'
    assert progress_text(item('file_change', changes=[{'path': r'C:\r\backend\x.py', 'kind': 'update'}])) == \
        '正在修改 x.py'
    assert progress_text({'type': 'item.completed', 'item': {'type': 'agent_message', 'text': '已经改好了'}}) == \
        '正在写：已经改好了'
    assert progress_text(item('web_search', query='q')) == '正在查资料'
    assert progress_text(item('mcp_tool_call', server='lingnet', tool='ask_peer')) == '正在使用工具 ask_peer'
    assert progress_text(item('reasoning', text='...')) == ''
    assert progress_text({'type': 'turn.started'}) == ''

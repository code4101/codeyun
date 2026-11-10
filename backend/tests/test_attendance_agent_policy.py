"""Attendance AI routing cannot restore historical model providers from saved inputs."""
import pytest

from backend.core.agents.contracts import AgentTaskRequest
from backend.core.agents.policy import resolve
from backend.core.agents.dispatch import dispatch_agent_task
from backend.core.agents.background import build_incident_prompt
from backend.core.ai.app_config import resolve_ai_app_runtime_config


def test_attendance_defaults_to_single_local_codex():
    plan = resolve(business='attendance')
    assert plan['main'] == 'codex' and plan['aux'] is None
    for pair in ('cc', 'ds', 'cc+ds'):
        with pytest.raises(ValueError, match='codex'):
            dispatch_agent_task(AgentTaskRequest('test', 'test', 'test', business='attendance', pair=pair))


@pytest.mark.parametrize('app', ['attendance-precheck', 'note-sheet-excel-import', 'note-sheet-clockin-link-detection'])
def test_attendance_app_ignores_historical_provider_and_credentials(app):
    result = resolve_ai_app_runtime_config(session=None, current_user=None, app_id=app,
        provider='deepseek', model='historical-model', base_url='https://example.invalid', api_key='synthetic')
    assert result['provider'] == 'codex-cli'
    assert result['model'] is None and result['api_key'] is None and result['base_url'] is None
    assert result['extra_providers'] == ()


def test_attendance_prompts_and_groups_use_the_attendance_boundary():
    prompt = build_incident_prompt(AgentTaskRequest('repair', 'failure', 'restore', business='attendance',
                                                  completion_criteria=('formal readback verified',)))
    assert '考勤技能' in prompt and '资金动作' in prompt
    assert 'Kernel/Cell' not in prompt


def test_attendance_dispatch_uses_durable_codex_owner(monkeypatch):
    import backend.core.agents.background as background
    seen = []
    monkeypatch.setattr(background, 'dispatch_codex', lambda request, **kw: seen.append(request) or {'provider': 'codex'})
    result = dispatch_agent_task(AgentTaskRequest('test', 'test', 'test', business='attendance'))
    assert result['provider'] == 'codex' and len(seen) == 1

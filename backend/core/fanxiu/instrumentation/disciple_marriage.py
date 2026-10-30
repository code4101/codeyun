"""Read synced marriage resources and the native automatic-marriage state."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from .runtime_memory import FanxiuRuntimeMemoryError, LuaRef
from .ui_runtime_context import acquire_lua_global_runtime_context


def read_disciple_marriage_snapshot() -> dict[str, Any]:
    """Observe DiscipleMgr without initializing UI or invoking game methods.

    DiscipleData.SetDiscipleMarryList partitions fullLvList by ``vo.marry``.
    DiscipleModel.AutoStart resets autoTimes; AutoStop clears autoStart while
    retaining that run's count. Missing optional model values use the same
    defaults as IsAuto/GetAutoTimes, only after synced lists prove readiness.
    """
    context = None
    try:
        context = acquire_lua_global_runtime_context(('DiscipleMgr',))
        reader = context.reader
        manager = context.loaded_manager_fields(
            'DiscipleMgr', frozenset({'LuaDiscipleMgr', 'InitSingleton'}))
        model = reader.fields(reader.fields(manager.get('inst')).get('Model'))
        data = reader.fields(model.get('Data'))
        sync = data.get('DiscipleSyn')
        if not isinstance(sync, LuaRef) or sync.kind != 'table':
            raise FanxiuRuntimeMemoryError('弟子同步数据尚未加载', code='not_loaded')
        counts = {}
        for field, label in (('unMarryList', 'unmarried_count'), ('marryList', 'married_count')):
            items, count = reader.list_items(data.get(field))
            if count is None or count < 0 or len(items) != count:
                raise FanxiuRuntimeMemoryError(f'{field} 尚未完整加载', code='not_loaded')
            counts[label] = count
        running = model.get('autoStart', False)
        completed = model.get('autoTimes', 0)
        if not isinstance(running, bool) or isinstance(completed, bool) or not isinstance(completed, (int, float)) or completed < 0 or int(completed) != completed:
            raise FanxiuRuntimeMemoryError('自动联姻状态无效')
        return {'available': True, 'complete': True, 'read_only': True,
                'source': 'DiscipleMgr.Model + DiscipleData synced marriage lists',
                **counts, 'auto_running': running, 'auto_completed_count': int(completed),
                'captured_at': datetime.now().astimezone().isoformat(),
                'evidence': {'pid': context.binding.pid,
                             'process_start_ticks': context.binding.process_start_ticks}}
    except Exception as exc:
        return {'available': False, 'complete': False, 'read_only': True,
                'reason': str(exc), 'error_type': type(exc).__name__}

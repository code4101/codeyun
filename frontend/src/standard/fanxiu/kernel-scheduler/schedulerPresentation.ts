import type { FanxiuDataAnnotationDoctorWatchLatestResponse, FanxiuInfoWindowSettings, FanxiuKernelSchedulerStatus, FanxiuKernelSchedulerTaskItem } from '@/api/fanxiu/scheduler'
import { subtaskStatusLabel } from './subtaskPresentation'

export function kernelPresentation(status: FanxiuKernelSchedulerStatus | null) {
  const enabled = status?.behavior_tree_enabled ?? true
  if (!status || (enabled && status.kernel?.alive == null)) return { state: 'loading', text: '加载中', title: '正在读取内核状态' }
  if (!enabled) return { state: 'disabled', text: '内核关闭', title: '点击打开内核' }
  if (!status.kernel?.alive) return { state: 'error', text: '内核异常', title: '内核子进程已停止，点击关闭后可重新开启' }
  return { state: 'enabled', text: '内核开启', title: '点击关闭内核' }
}

export function schedulerJobs(tasks: FanxiuKernelSchedulerTaskItem[]) {
  return tasks.filter(task => task.supported !== false && isBusinessTask(task)).sort((left, right) => (
    taskTriggerValue(left) - taskTriggerValue(right)
    || (Number(left.dispatch_order) > 0 ? Number(left.dispatch_order) : 10_000)
      - (Number(right.dispatch_order) > 0 ? Number(right.dispatch_order) : 10_000)
    || String(left.label || left.id).localeCompare(String(right.label || right.id), 'zh-CN')
  ))
}

export function scheduledRows(jobs: FanxiuKernelSchedulerTaskItem[], dailyExpanded: boolean) {
  const daily = jobs.filter(task => !task.aggregate)
  const rows: { task?: FanxiuKernelSchedulerTaskItem; dailyGroup?: boolean; nested?: boolean }[] = []
  let inserted = false
  for (const task of jobs) {
    if (task.aggregate) rows.push({ task })
    else if (!inserted) {
      inserted = true
      rows.push({ dailyGroup: true })
      if (dailyExpanded) rows.push(...daily.map(task => ({ task, nested: true })))
    }
  }
  const next = daily.find(task => Number.isFinite(taskTriggerValue(task)))
  return { rows, daily: {
    count: daily.length, running: daily.some(task => task.last_result === 'running'), expanded: dailyExpanded,
    next: next ? nextTriggerText(next) : '', nextHint: next ? nextTriggerTitle(next) : '',
  } }
}

export function describeJob(task: FanxiuKernelSchedulerTaskItem) {
  return {
    nameHint: `${taskMetaText(task)} · ${taskDispatchLevel(task)}级`,
    level: taskDispatchLevelClass(task), status: taskBusinessStatus(task), statusText: taskStatusText(task),
    next: nextTriggerText(task), nextHint: nextTriggerTitle(task),
  }
}

export function dateTimeInputValue(value: string) {
  const parsed = parseSchedulerTime(value)
  if (!parsed) return ''
  return `${parsed.getFullYear()}-${pad2(parsed.getMonth() + 1)}-${pad2(parsed.getDate())}T${pad2(parsed.getHours())}:${pad2(parsed.getMinutes())}:${pad2(parsed.getSeconds())}`
}

export const defaultInfoWindowSettings: FanxiuInfoWindowSettings = {
  enabled: true,
  auto_refresh: false,
  show_adb_frame: false,
  adb_mouse_control: true,
  auto_fit_window: true,
  show_scene_id: true,
  show_scene_score: true,
  show_scene_identity_shapes: true,
  show_all_shapes: false,
  show_magic_crystal: true,
  show_xutian_currency: true,
};

const isBusinessTask = (task: FanxiuKernelSchedulerTaskItem) => {
  if (['go_scene', 'hide_floating_window', 'maintenance_recovery'].includes(task.task_type)) return false;
  const label = task.label || '';
  if (/到.*#\d+|隐藏浮动窗|到世界|到设置页/.test(label)) return false;
  return true;
};

const taskTriggerValue = (task: FanxiuKernelSchedulerTaskItem) => {
  const exact = parseSchedulerTime(task.next_time || '');
  return exact?.getTime() ?? Number.POSITIVE_INFINITY;
};

const taskMetaText = (task: FanxiuKernelSchedulerTaskItem) => {
  return task.trigger_description || '';
};

const taskBusinessStatus = (task: FanxiuKernelSchedulerTaskItem) => {
  if (task.last_result === 'running') return 'running';
  return ({ success: 'last_success', error: 'error', interrupted: 'interrupted', stopped: 'interrupted' } as Record<string, string>)[task.last_result || ''] || 'scheduled';
};
export const taskStatusText = (task: FanxiuKernelSchedulerTaskItem) => {
  const state = taskBusinessStatus(task);
  return state === 'last_success' ? '' : state === 'interrupted' ? '已中断' : subtaskStatusLabel(state);
};

const pad2 = (value: number) => String(value).padStart(2, '0');

const parseSchedulerTime = (value: string) => {
  const text = String(value || '').trim();
  if (!text) return null;
  const date = new Date(text.replace(' ', 'T'));
  return Number.isFinite(date.getTime()) ? date : null;
};

const formatSchedulerTime = (value: string) => {
  const date = parseSchedulerTime(value);
  if (!date) return value;
  const now = new Date();
  const time = `${pad2(date.getHours())}:${pad2(date.getMinutes())}`;
  const isSameDate = date.getFullYear() === now.getFullYear()
    && date.getMonth() === now.getMonth()
    && date.getDate() === now.getDate();
  if (isSameDate) return time;
  const tomorrow = new Date(now);
  tomorrow.setDate(tomorrow.getDate() + 1);
  if (date.toDateString() === tomorrow.toDateString()) return `明日 ${time}`;
  const monthDayTime = `${pad2(date.getMonth() + 1)}-${pad2(date.getDate())} ${time}`;
  if (date.getFullYear() === now.getFullYear()) return monthDayTime;
  return `${date.getFullYear()}-${monthDayTime}`;
};

const nextTriggerText = (task: FanxiuKernelSchedulerTaskItem) => {
  if (task.next_time) return formatSchedulerTime(task.next_time);
  return '';
};

export const nextTriggerTitle = (task: FanxiuKernelSchedulerTaskItem) => {
  if (!task.next_time) return '作业尚未设置下次触发时间';
  const bias = Number(task.schedule_bias_minutes || 0);
  if (bias <= 0) return task.next_time;
  return `原始 ${task.original_next_time || task.next_time}；时间编排 +${bias} 分钟`;
};

export const canRunTaskEarly = (task: FanxiuKernelSchedulerTaskItem) => {
  const nextTime = parseSchedulerTime(task.next_time || '');
  return Boolean(nextTime && nextTime.getTime() > Date.now());
};

export const taskDispatchLevel = (task: Pick<FanxiuKernelSchedulerTaskItem, 'dispatch_level'>) => (
  Math.min(5, Math.max(0, Number(task.dispatch_level) || 0))
);

export const taskDispatchLevelClass = (task: Pick<FanxiuKernelSchedulerTaskItem, 'dispatch_level'>) => (
  `is-level-${taskDispatchLevel(task)}`
);

const formatHeartbeatAge = (seconds: number) => {
  const safeSeconds = Number.isFinite(seconds) ? Math.max(0, seconds) : 0;
  if (safeSeconds < 60) return `${Math.round(safeSeconds)}s`;
  if (safeSeconds < 3600) {
    const minutes = safeSeconds / 60;
    const value = minutes < 10 ? Math.round(minutes * 10) / 10 : Math.round(minutes);
    return `${value}min`;
  }
  const hours = safeSeconds / 3600;
  const value = hours < 10 ? Math.round(hours * 10) / 10 : Math.round(hours);
  return `${value}hour`;
};

export function doctorPresentation(latest: Partial<FanxiuDataAnnotationDoctorWatchLatestResponse> | null) {
  const snapshot = latest?.snapshot
  const severity = String(snapshot?.severity || '')
  const labels: Record<string, string> = { blocked: '阻塞', error: '错误', attention: '待执行', ok: '正常' }
  const heartbeat = latest?.heartbeat
  const age = Number(heartbeat?.age_seconds || 0)
  const due = Number(snapshot?.due_task_count || 0)
  const stale = Number(snapshot?.stale_due_count ?? snapshot?.stale_due_success_count ?? 0)
  const blocked = Number(snapshot?.blocked_due_count || 0)
  const oldSuccess = Number(snapshot?.stale_due_success_count || 0)
  const counts = due || stale || blocked || oldSuccess
    ? [`到期 ${due}`, `未推进 ${stale}`, blocked ? `阻断 ${blocked}` : '', oldSuccess ? `旧成功 ${oldSuccess}` : ''].filter(Boolean).join(' / ') : ''
  const target = snapshot?.annotation_targets?.[0]
  const blockerTitle = String(snapshot?.blocked_by?.[0]?.title || '').trim()
  const annotationTitle = target?.title?.trim() || (['游戏公告', '灵祖奖励浮层'].includes(blockerTitle) ? blockerTitle : '')
  return {
    visible: latest?.exists,
    severityText: labels[severity] || '未巡检',
    severityClass: labels[severity] ? `is-${severity}` : 'is-unknown',
    summary: snapshot?.summary || latest?.message || '', checkedAt: snapshot?.checked_at,
    heartbeat: heartbeat?.active ? '外部 Scheduler 在线'
      : age > 0 ? `外部 Scheduler 失联 ${formatHeartbeatAge(age)}` : '外部 Scheduler 未确认',
    active: heartbeat?.active, counts, action: snapshot?.action_required?.[0] || '', target, annotationTitle,
  }
}

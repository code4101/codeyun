import type {
  AttendanceConfigBootstrapDevice, AttendanceConfigResponse, AttendanceConfigUpdateRequest,
  AttendanceCourseDataFlowConfigResponse, AttendanceCourseDataStepRunnerConfig, AttendanceOrderLookupMode,
} from '@/api/attendance-configs'

export type FlowDraft = {
  browser: string
  host: string
  steps: Record<string, string>
}

export type OrderDraft = {
  device: string
  reminders: string
  lookup: AttendanceOrderLookupMode
  password: string
  clearPassword: boolean
}

export interface DeviceOption {
  id: string
  label: string
  selectable: boolean
}

const titles = [
  '浏览器同步动态课程目录与表格模板', '课程数据浏览器导入原始数据', '课程数据聚合与写回',
  '课程数据返款计算与高亮', '课程数据上午浏览器检查', '课程数据上午处理', '课程数据上午收尾',
]

export function stepRunners(config: AttendanceCourseDataFlowConfigResponse): AttendanceCourseDataStepRunnerConfig[] {
  const configured = new Map(config.course_data_flow.step_runners?.map(runner => [runner.step, runner]) ?? [])
  return titles.map((title, step) => {
    const role = [2, 3, 5].includes(step) ? 'data_host' : 'browser_device'
    return configured.get(step) ?? { step, title, default_role: role, effective_role: role }
  })
}

export function flowDraft({ course_data_flow: flow }: AttendanceCourseDataFlowConfigResponse): FlowDraft {
  return {
    browser: flow.browser_device_entry_id ?? '',
    host: flow.data_device_entry_id ?? '',
    steps: Object.fromEntries(titles.map((_, step) => [step, flow.step_device_entry_ids?.[String(step)] ?? ''])),
  }
}

export function orderDraft({ service }: AttendanceConfigResponse): OrderDraft {
  return {
    device: service.execution_device_entry_id ?? '',
    reminders: (service.scan_reminder_users ?? []).join('\n'),
    lookup: service.order_lookup_mode || 'browser_only',
    password: '',
    clearPassword: false,
  }
}

export function orderPayload(draft: OrderDraft): AttendanceConfigUpdateRequest {
  const password = draft.password.trim()
  return {
    execution_device_entry_id: draft.device,
    scan_reminder_users: draft.reminders.split(/\r?\n/).map(entry => entry.trim()).filter(Boolean),
    order_lookup_mode: draft.lookup,
    ...(draft.clearPassword ? { clear_order_operation_password: true } : password ? { order_operation_password: password } : {}),
  }
}

export function deviceOptions(
  devices: AttendanceConfigBootstrapDevice[], order: AttendanceConfigResponse, flow: AttendanceCourseDataFlowConfigResponse,
): DeviceOption[] {
  const options = devices.map(entry => {
    const name = entry.name || entry.alias || entry.device?.name || '未命名设备'
    const location = entry.mode === 'local' ? '本地设备' : '远程设备'
    return { id: entry.id, label: `${name} · ${location}${entry.is_active ? '' : '（已停用）'}`, selectable: entry.is_active }
  })
  function addSaved(id: string | null | undefined, label?: string) {
    if (id && !options.some(option => option.id === id)) {
      options.unshift({ id, label: label ? `${label}（已配置）` : `设备不可用（${id}）`, selectable: false })
    }
  }
  addSaved(order.service.execution_device_entry_id, order.current_execution_device?.name)
  addSaved(flow.course_data_flow.browser_device_entry_id, flow.current_browser_device?.name)
  addSaved(flow.course_data_flow.data_device_entry_id, flow.current_data_device?.name)
  for (const runner of stepRunners(flow)) {
    addSaved(flow.course_data_flow.step_device_entry_ids?.[String(runner.step)] ?? runner.configured_device_entry_id, runner.device?.name)
  }
  return options
}

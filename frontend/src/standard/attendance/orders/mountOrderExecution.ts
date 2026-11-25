import { createApp, h, shallowRef } from 'vue'
import type { AttendanceConfigResponse } from '@/api/attendance'
import OrderExecution from './OrderExecution.vue'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'

export interface OrderExecutionState {
  userId: number | undefined
  username: string | undefined
  config: AttendanceConfigResponse | null
  configLoading: boolean
  active: boolean
}

export function mountOrderExecution(host: HTMLElement, initial: OrderExecutionState, signal: AbortSignal, refreshHistory: () => void) {
  const props = shallowRef(initial)
  const app = createApp({ render: () => h(OrderExecution, { ...props.value, signal, onRefreshHistory: refreshHistory }) })
  app.mount(host)
  return {
    update: (value: OrderExecutionState) => { props.value = value },
    unmount: () => { app.unmount() },
  }
}

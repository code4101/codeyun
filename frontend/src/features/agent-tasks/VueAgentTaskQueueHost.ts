import { createElement } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { defineComponent, h, inject, onBeforeUnmount, shallowRef, watchEffect, type PropType } from 'vue'
import { accountSessionKey } from '@/store/userStore'
import { AgentTaskQueue, type AgentTaskQueueHandle } from './AgentTaskQueue'

export default defineComponent({
  props: { documentId: String as PropType<string | null> },
  setup(props, { expose }) {
    const account = inject(accountSessionKey, null)
    const host = shallowRef<HTMLElement | null>(null)
    let root: Root | undefined
    let queue: AgentTaskQueueHandle | null = null
    const bind = (value: AgentTaskQueueHandle | null) => { queue = value }
    watchEffect(() => {
      if (!host.value) return
      root ??= createRoot(host.value)
      root.render(createElement(AgentTaskQueue, { ref: bind, account, documentId: props.documentId }))
    }, { flush: 'post' })
    expose({ reload: () => queue?.reload() ?? Promise.resolve() })
    onBeforeUnmount(() => { queueMicrotask(() => root?.unmount()) })
    return () => h('div', { ref: host, style: { height: '100%', minHeight: 0 } })
  },
})

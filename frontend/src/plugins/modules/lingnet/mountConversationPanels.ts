import { createElement, lazy, Suspense, type ReactNode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { defineComponent, h, onBeforeUnmount, ref, watchPostEffect, type PropType } from 'vue'
import type { ChatInfo } from '@lingnet/api'
import type { SidebarMenuContent, SidebarMenuTarget } from '@lingnet/sidebarMenu'
import type { NewSessionControlHandle } from './LingnetNewSessionControl'

const SidebarMenu = lazy(() => import('./LingnetSidebarMenu'))
const NewSessionControl = lazy(() => import('./LingnetNewSessionControl'))

export function mountReactPanel(signal: AbortSignal, render: () => ReactNode, hostClass = 'lingnet-session-note-host',
  fallback: ReactNode = createElement('p', { role: 'status' }, '正在加载会话面板…'), tag = 'div') {
  const host = ref<HTMLElement>()
  let root: Root | undefined
  watchPostEffect(() => {
    if (!host.value || signal.aborted) return
    root ??= createRoot(host.value)
    root.render(createElement(Suspense, { fallback }, render()))
  })
  onBeforeUnmount(() => {
    const mounted = root
    queueMicrotask(() => mounted?.unmount())
  })
  return () => h(tag, { ref: host, class: hostClass })
}

export function conversationPanels(signal: AbortSignal) {
  return {
    newSessionControl: defineComponent({
      props: {
        modelValue: { type: String, default: '' },
        backends: { type: Array as PropType<ChatInfo[]>, required: true },
        active: { type: Boolean, default: true },
      },
      emits: ['update:modelValue', 'create'],
      setup(props, { emit, expose }) {
        let control: NewSessionControlHandle | null = null
        const setControl = (handle: NewSessionControlHandle | null) => { control = handle }
        expose({ handleClose: () => control?.close() })
        function canChoose(id: string) {
          return props.active && !signal.aborted && props.backends.some(item => item.id === id && item.available)
        }
        return mountReactPanel(signal, () => createElement(NewSessionControl, {
          choice: props.modelValue, backends: props.backends.map(({ id, label, available }) => ({ id, label, available })),
          active: props.active, ref: setControl,
          onSelect: id => { if (canChoose(id)) emit('update:modelValue', id) },
          onCreate: id => { if (canChoose(id)) emit('create', id) },
        }), 'lingnet-new-session-host', null, 'span')
      },
    }),
    sidebarMenu: defineComponent({
      props: {
        target: { type: Object as PropType<SidebarMenuTarget>, required: true },
        content: { type: Object as PropType<SidebarMenuContent>, required: true },
      },
      emits: ['close', 'choose', 'toggle'],
      setup(props, { emit }) {
        const close = () => emit('close')
        return mountReactPanel(signal, () => createElement(SidebarMenu, {
          target: props.target, content: props.content, close,
          choose: command => { if (!signal.aborted) emit('choose', command) },
          toggle: (id, visible) => { if (!signal.aborted) emit('toggle', id, visible) },
        }), 'lingnet-sidebar-menu-host', null)
      },
    }),
  }
}

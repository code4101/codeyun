import { createElement, lazy, Suspense, type ReactNode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { defineComponent, h, onBeforeUnmount, ref, watchPostEffect, type PropType } from 'vue'
import { injectSessionExcerpts } from '@lingnet/chat/sessionExcerpts'
import type { SessionContext } from '@lingnet/chat/contextEvidence'
import type { AgentRow } from '@lingnet/chat/subagents'
import type { LingnetHostApi } from './lingnetHostApi'
import type { SessionExcerptsView } from './LingnetSessionExcerpts'

const Memos = lazy(() => import('./LingnetSessionMemos'))
const Excerpts = lazy(() => import('./LingnetSessionExcerpts'))
const Context = lazy(() => import('./LingnetSessionInfo').then(module => ({ default: module.LingnetSessionContext })))
const Agents = lazy(() => import('./LingnetSessionInfo').then(module => ({ default: module.LingnetSessionAgents })))
const SideQuestions = lazy(() => import('./LingnetSideQuestions'))
const DeviceMessages = lazy(() => import('./LingnetDeviceMessages'))

function mountReactPanel(signal: AbortSignal, render: () => ReactNode) {
  const host = ref<HTMLElement>()
  let root: Root | undefined
  watchPostEffect(() => {
    if (!host.value || signal.aborted) return
    root ??= createRoot(host.value)
    root.render(createElement(Suspense, { fallback: createElement('p', { role: 'status' }, '正在加载会话面板…') }, render()))
  })
  onBeforeUnmount(() => {
    const mounted = root
    queueMicrotask(() => mounted?.unmount())
  })
  return () => h('div', { ref: host, class: 'lingnet-session-note-host' })
}

export function sessionAuxiliaryPanels(api: LingnetHostApi, signal: AbortSignal) {
  return {
    deviceMessages: defineComponent({
      props: { peer: { type: String, required: true } },
      setup(props) {
        return mountReactPanel(signal, () => createElement(DeviceMessages, { ...props, api, signal, key: props.peer }))
      },
    }),
    sideQuestions: defineComponent({
      props: {
        ai: { type: String, required: true },
        sessionId: { type: String, required: true },
        cwd: { type: String, required: true },
        viewerId: String,
        headerTarget: Object as PropType<HTMLElement | null>,
        titleTarget: Object as PropType<HTMLElement | null>,
      },
      setup(props) {
        return mountReactPanel(signal, () => createElement(SideQuestions, {
          ...props, api, signal, key: props.viewerId ?? '',
        }))
      },
    }),
    context: defineComponent({
      props: {
        context: { type: Object as PropType<SessionContext | null>, default: null },
        cwd: { type: String, required: true },
        ai: { type: String, required: true },
        sessionId: { type: String, required: true },
      },
      setup(props) {
        return mountReactPanel(signal, () => createElement(Context, { ...props }))
      },
    }),
    agents: defineComponent({
      props: {
        rows: { type: Array as PropType<AgentRow[] | null>, default: null },
        sessionId: { type: String, required: true },
        unavailable: Boolean,
      },
      setup(props) {
        return mountReactPanel(signal, () => createElement(Agents, { ...props }))
      },
    }),
    memos: defineComponent({
      props: { ai: { type: String, required: true }, sessionId: { type: String, required: true }, active: Boolean },
      emits: ['count'],
      setup(props, { emit }) {
        const count = (ai: string, session: string, size: number) => emit('count', ai, session, size)
        return mountReactPanel(signal, () => createElement(Memos, {
          ...props, key: JSON.stringify([props.ai, props.sessionId]), api, signal, count,
        }))
      },
    }),
    excerpts: defineComponent({
      props: { active: Boolean },
      emits: ['jump'],
      setup(props, { emit }) {
        const store = injectSessionExcerpts()
        if (!store) throw new Error('会话摘录状态尚未连接')
        return mountReactPanel(signal, () => {
          const scope = store.key.value
          const inScope = () => {
            signal.throwIfAborted()
            if (store.key.value !== scope) throw new Error('会话已切换')
          }
          const view: SessionExcerptsView = {
            scope, rows: [...store.rows.value], loading: store.loading.value, error: store.error.value,
            ensure: store.ensure, reload: store.reload,
            read: async mid => { inScope(); return store.read(mid) },
            edit: async (mid, text) => { inScope(); return store.edit(mid, text) },
            toggle: async (mid, remove) => { if (!signal.aborted && store.key.value === scope) await store.toggle(mid, remove) },
          }
          return createElement(Excerpts, { key: scope, view, signal, active: props.active, jump: mid => {
            if (!signal.aborted && store.key.value === scope) emit('jump', mid)
          } })
        })
      },
    }),
  }
}

import { createElement, createRef, lazy, Suspense } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { defineComponent, h, onBeforeUnmount, ref, shallowRef, watch, watchPostEffect, type PropType } from 'vue'
import type { LingnetHostApi } from './lingnetHostApi'
import type { SessionDocumentContext } from './LingnetSessionDocument'

const Memory = lazy(() => import('./LingnetMemory'))
const Skills = lazy(() => import('./LingnetSkills'))

/** Vue owns the dock slots. One React root owns each list and its two portals. */
export function sessionDocumentPanels(api: LingnetHostApi, signal: AbortSignal) {
  function hostFor(Panel: typeof Memory | typeof Skills) {
    return defineComponent({
      props: {
        agent: String as PropType<SessionDocumentContext['agent']>,
        cwd: String,
        mode: String as PropType<SessionDocumentContext['mode']>,
        detailActive: { type: Boolean, default: true },
        detailTarget: Object as PropType<HTMLElement | null>,
        outlineTarget: Object as PropType<HTMLElement | null>,
      },
      setup(props) {
        const host = ref<HTMLElement>()
        const leave = createRef<() => boolean>()
        const scope = () => ({ agent: props.agent, cwd: props.cwd, mode: props.mode })
        const scopeKey = (value: ReturnType<typeof scope>) => JSON.stringify([value.agent, value.cwd, value.mode])
        const current = shallowRef(scope())
        const stale = ref(false)
        let root: Root | undefined

        function updateScope() {
          const next = scope()
          if (scopeKey(current.value) === scopeKey(next)) { stale.value = false; return }
          if (leave.current && !leave.current()) { stale.value = true; return }
          current.value = next
          stale.value = false
        }
        watch(() => scopeKey(scope()), updateScope, { flush: 'post' })

        watchPostEffect(() => {
          if (!host.value || signal.aborted) return
          root ??= createRoot(host.value)
          const context: SessionDocumentContext = {
            ...current.value, leave, active: props.detailActive,
            detailTarget: props.detailTarget ?? null, outlineTarget: props.outlineTarget ?? null,
          }
          root.render(createElement(Suspense, { fallback: createElement('p', { role: 'status' }, '正在加载文档列表…') },
            createElement(Panel, { key: scopeKey(current.value), api, signal, context })))
        })
        onBeforeUnmount(() => {
          const mounted = root
          queueMicrotask(() => mounted?.unmount())
        })
        return () => h('div', { class: 'lingnet-session-document-shell' }, [
          stale.value && h('p', { class: 'lingnet-session-document-stale', role: 'status' }, [
            '仍在查看上一会话的文档。 ',
            h('button', { type: 'button', onClick: updateScope }, '切换到当前会话'),
          ]),
          h('div', { ref: host, class: 'lingnet-session-document-host' }),
        ])
      },
    })
  }

  return { memory: hostFor(Memory), skills: hostFor(Skills) }
}

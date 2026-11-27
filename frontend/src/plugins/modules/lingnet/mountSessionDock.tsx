import React, { useCallback, useSyncExternalStore, type ComponentProps } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { createVNode, defineComponent, h, onBeforeUnmount, ref, shallowReactive, shallowRef, Teleport, watchPostEffect, type PropType } from 'vue'
import { WorkbenchDock, type WorkbenchDockHandle } from '@/components/docking/WorkbenchDock'
import type { WorkbenchDockState } from '@lingnet/workbench/dockStore'

type SetTarget = (name: string, element: HTMLDivElement | null) => void

function DockSlotTarget({ name, bind }: { name: string; bind: SetTarget }) {
  const attach = useCallback((element: HTMLDivElement | null) => { bind(name, element) }, [name, bind])
  return <div ref={attach} style={{ display: 'contents' }} />
}

type SessionDockProps = Omit<ComponentProps<typeof WorkbenchDock>, 'layout' | 'tools' | 'actions' | 'request'> & { dock: WorkbenchDockState }

function SessionDock({ dock, ...props }: SessionDockProps) {
  const { layout, request } = useSyncExternalStore(dock.subscribe, dock.getSnapshot)
  return <WorkbenchDock {...props} layout={layout} tools={dock.tools} actions={dock} request={request} />
}

/** Vue owns the conversation slots. React moves their stable portal targets with each tool. */
export function sessionDock(signal: AbortSignal) {
  return defineComponent({
    props: {
      dock: { type: Object as PropType<WorkbenchDockState>, required: true },
      contentScroll: { type: String as PropType<'auto' | 'hidden'>, default: 'auto' },
    },
    emits: ['toolSelected'],
    setup(props, { slots, emit, expose }) {
      const host = ref<HTMLElement>()
      const targets = shallowReactive(new Map<string, HTMLDivElement>())
      const visible = shallowRef<readonly string[]>([])
      const controls = { current: null as WorkbenchDockHandle | null }
      let root: Root | undefined
      const bind: SetTarget = (name, element) => { if (element) targets.set(name, element); else targets.delete(name) }
      const contentFor = (name: string) => slots[name] ? <DockSlotTarget name={name} bind={bind} /> : null
      const onToolSelected = (id: string) => { if (!signal.aborted) emit('toolSelected', id) }
      const onVisibleTools = (ids: readonly string[]) => {
        if (ids.length !== visible.value.length || ids.some((id, index) => id !== visible.value[index])) visible.value = ids
      }
      expose({
        closeMobileTool: () => controls.current?.closeMobileTool(),
        isToolVisible: (id: string) => visible.value.includes(id),
      })

      watchPostEffect(() => {
        if (!host.value || signal.aborted) return
        root ??= createRoot(host.value)
        root.render(<SessionDock dock={props.dock}
          controls={controls} onVisibleTools={onVisibleTools} onMobileToolSelected={onToolSelected}
          contentScroll={props.contentScroll} nestedMoveMenu
          header={contentFor('content-header')} renderTool={contentFor}
          renderTitle={id => contentFor(`${id}-title`)} renderActions={id => contentFor(`${id}-actions`)}>
          {contentFor('default')}
        </SessionDock>)
      })
      onBeforeUnmount(() => { queueMicrotask(() => root?.unmount()) })

      return () => [
        h('div', { ref: host, class: 'lingnet-dock-host', style: 'display: contents' }),
        ...[...targets].map(([name, target]) => createVNode(Teleport, { key: name, to: target },
          slots[name]?.({ active: visible.value.includes(name) }))),
      ]
    },
  })
}

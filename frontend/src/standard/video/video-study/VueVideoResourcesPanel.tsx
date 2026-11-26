import React, { useLayoutEffect, useRef } from 'react'
import { createApp, h, shallowRef, watchEffect } from 'vue'
import { contextMenuDirective } from '@/directives/contextMenu'
import VideoResourcesTool from './VideoResourcesTool.vue'
import '@/directives/contextMenu.css'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'

export interface StudyResourceHandle {
  add(): Promise<void> | undefined
  openSearch(): Promise<void> | undefined
  visible(): boolean
}

interface Props {
  id: string
  group: 'bilibili' | 'chan' | 'titan'
  ownerId: string
  selectedId: string
  positions: Readonly<Record<string, number>>
  onOpen: (id: string) => void
  onPanel: (id: string, panel: StudyResourceHandle | null) => void
  onImporting?: (importing: boolean) => void
}

export default function VueVideoResourcesPanel(props: Props) {
  const host = useRef<HTMLDivElement>(null)
  const [model] = React.useState(() => shallowRef(props))
  useLayoutEffect(() => { model.value = props }, [model, props])
  useLayoutEffect(() => {
    const node = host.current!
    const panel = shallowRef<InstanceType<typeof VideoResourcesTool> | null>(null)
    const { onPanel, onImporting, id } = model.value
    const handle: StudyResourceHandle = {
      add: () => panel.value?.add(), openSearch: () => panel.value?.openSearch(),
      visible: () => Boolean(node.parentElement?.getClientRects().length),
    }
    const app = createApp({
      setup() {
        watchEffect(() => {
          onPanel(id, panel.value ? handle : null)
          onImporting?.(panel.value?.importing ?? false)
        }, { flush: 'post' })
        return () => {
          const { group, ownerId, selectedId, positions, onOpen } = model.value
          return h(VideoResourcesTool, { ref: panel, group, ownerId, selectedId, positions, onOpen })
        }
      },
    })
    app.directive('context-menu', contextMenuDirective)
    app.mount(node)
    return () => { onPanel(id, null); app.unmount() }
  }, [model])
  return <div ref={host} style={{ display: 'contents' }} />
}

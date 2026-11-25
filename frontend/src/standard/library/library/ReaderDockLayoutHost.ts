import { createElement } from 'react'
import { defineComponent, h, inject, type PropType } from 'vue'
import { useVueWorkbenchDockHost } from '@/components/docking/VueWorkbenchDockHost'
import type { DockController } from '@/components/docking/useDockLayout'
import { useUiPresentation } from '@/router/useUiPresentation'
import { ReaderDockLayout, type ReaderDockTargets } from './ReaderDockLayout'
import { ReaderStatus } from './ReaderStatus'
import { bookDockTools, pdfDockTools, skillDockTools } from './readerDockTools'
import { useReaderPresentation } from './readerPresentation'
import { readerCentralViewContext, readerTabContext, useReaderDock } from './readerWorkspaceContext'
import type { ReaderTab } from './readerWorkspaceState'
import { useReaderWorkspace } from './useReaderWorkspace'

const ReaderDockLayoutHost = defineComponent({
  inheritAttrs: false,
  props: { dock: { type: Object as PropType<DockController>, required: true }, fontSize: Number, loading: Boolean },
  emits: { resized: () => true, contextMenu: (_event: MouseEvent) => true, fontSize: (_value: number) => true },
  setup(props, { slots, emit }) {
    const { showWorkbench } = useUiPresentation()
    const presentation = useReaderPresentation()
    const tab = inject(readerTabContext, null)
    const central = inject(readerCentralViewContext, null)
    const workspace = central ? useReaderWorkspace() : null
    const onFontSize = (value: number) => emit('fontSize', value)
    const onResized = () => emit('resized')
    const onContextMenu = (event: MouseEvent) => emit('contextMenu', event)
    const register = ({ shelf, header, settings }: ReaderDockTargets, fontSize?: number) => {
      if (!central) return () => {}
      central.target.value = shelf
      central.header.value = header
      central.settings.value = { element: settings, fontSize, onFontSize }
      return () => {
        if (central.target.value !== shelf) return
        central.target.value = null
        central.header.value = null
        central.settings.value = null
      }
    }
    return useVueWorkbenchDockHost(slots, () => ({
      dock: props.dock, contentOnly: !showWorkbench.value || Boolean(presentation?.active.value), contentScroll: 'auto',
      onResized, onContextMenu,
    }), dock => createElement(ReaderDockLayout, { ...dock,
      children: props.loading ? createElement(ReaderStatus, { message: '正在加载阅读器…' }) : dock.children,
      central: central ? {
        active: tab?.active.value ?? true,
        shelfActive: central.shelfActive.value,
        settingsActive: (tab?.active.value ?? true) && Boolean(workspace?.settingsActive),
        fontSize: props.fontSize,
        register,
      } : undefined,
    }))
  },
})

const readerTools = { pdf: pdfDockTools, skill: skillDockTools, ebook: bookDockTools }
export const ReaderLoadingViewHost = defineComponent({
  props: { kind: { type: String as PropType<ReaderTab['kind']>, required: true } },
  setup(props) {
    const dock = useReaderDock('', readerTools[props.kind])
    return () => h(ReaderDockLayoutHost, { dock, loading: true })
  },
})

export default ReaderDockLayoutHost

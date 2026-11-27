import { ElLoading } from 'element-plus'
import { createApp, h, ref, shallowRef } from 'vue'
import type { Device } from '@/api/deviceEntries'
import { contextMenuDirective } from '@/directives/contextMenu'
import type { BrowserQuery } from '@/router/resolveCompatibility'
import type { AnnotationBurstPanel, AnnotationControls, AnnotationImageCompare, AnnotationMode, AnnotationSceneGraph, AnnotationWorkspaceHandle } from './annotationControls'
import type { GameMacroConfig } from './gameMacroConfig'
import AnnotationWorkspace from './AnnotationWorkspace.vue'
import '@/directives/contextMenu.css'
import 'element-plus/es/components/loading/style/css'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'

export function mountAnnotationWorkspace(host: HTMLElement, entryId: string,
  devices: Device[], mode: AnnotationMode, initialQuery: BrowserQuery, signal: AbortSignal,
  getGameMacroConfig: () => GameMacroConfig,
  report: (controls: AnnotationControls) => void,
  reportSceneGraph: (graph: AnnotationSceneGraph | null) => void,
  reportBurstPanel: (panel: AnnotationBurstPanel | null) => void,
  openImageCompare: (request: AnnotationImageCompare) => void,
): AnnotationWorkspaceHandle {
  signal.throwIfAborted()
  const query = shallowRef(initialQuery)
  const workspace = ref<{ flush: () => Promise<boolean> } | null>(null)
  const app = createApp({ render: () => h(AnnotationWorkspace, {
    ref: workspace, entryId, devices, mode, query: query.value, signal, getGameMacroConfig, report, reportSceneGraph,
    reportBurstPanel, openImageCompare,
  }) })
  app.directive('context-menu', contextMenuDirective)
  app.directive('loading', ElLoading.directive)
  app.mount(host)
  return {
    flush: async () => await workspace.value?.flush() ?? true,
    setQuery: value => { if (!signal.aborted) query.value = value },
    unmount: () => { app.unmount() },
  }
}

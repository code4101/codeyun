import { createApp, h, ref, shallowRef } from 'vue'
import type { Device } from '@/api/deviceEntries'
import type { BrowserQuery } from '@/router/resolveCompatibility'
import type { AnnotationBurstPanel, AnnotationControls, AnnotationImageCompare, AnnotationMode, AnnotationSceneGraph, AnnotationWorkspaceHandle } from './annotationControls'
import type { GameMacroConfig } from './gameMacroConfig'
import type { ShapeToleranceRequest } from './shapeTolerance'
import type { ShapeMaskPanel } from './shapeMaskPanel'
import type { ShapeRecognitionPanel } from './shapeRecognitionPanel'
import type { LiveAnnotationSurface } from './LiveAnnotationViewport'
import type { ScreenshotAnnotationSurface } from './ScreenshotAnnotationViewport'
import type { AnnotationWorkbenchDetailsSurface } from './AnnotationWorkbenchDetails'
import type { AnnotationAssetToolbarSurface } from './AnnotationAssetToolbar'
import type { AnnotationAssetTreeSurface } from './AnnotationAssetTree'
import type { AnnotationRecognitionTreeSurface, AnnotationShapeTreeSurface } from './AnnotationDetailTrees'
import type { ShapeInspectorSurface } from './shapeInspector'
import AnnotationWorkspace from './AnnotationWorkspace.vue'
import '@/directives/contextMenu.css'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'

export function mountAnnotationWorkspace(host: HTMLElement, entryId: string,
  devices: Device[], mode: AnnotationMode, initialQuery: BrowserQuery, signal: AbortSignal,
  getGameMacroConfig: () => GameMacroConfig,
  report: (controls: AnnotationControls) => void,
  reportSceneGraph: (graph: AnnotationSceneGraph | null) => void,
  reportBurstPanel: (panel: AnnotationBurstPanel | null) => void,
  openImageCompare: (request: AnnotationImageCompare) => void,
  openShapeTolerance: (request: ShapeToleranceRequest) => void,
  reportShapeMask: (panel: ShapeMaskPanel | null) => void,
  reportShapeRecognition: (panel: ShapeRecognitionPanel | null) => void,
  reportLiveSurface: (surface: LiveAnnotationSurface | null) => void,
  reportWorkbenchDetails: (surface: AnnotationWorkbenchDetailsSurface | null) => void,
  reportAssetToolbar: (surface: AnnotationAssetToolbarSurface | null) => void,
  reportAssetTree: (surface: AnnotationAssetTreeSurface | null) => void,
  reportShapeTree: (surface: AnnotationShapeTreeSurface | null) => void,
  reportRecognitionTree: (surface: AnnotationRecognitionTreeSurface | null) => void,
  reportShapeInspector: (surface: ShapeInspectorSurface | null) => void,
  reportScreenshotSurface: (surface: ScreenshotAnnotationSurface | null) => void,
): AnnotationWorkspaceHandle {
  signal.throwIfAborted()
  const query = shallowRef(initialQuery)
  const workspace = ref<{ flush: () => Promise<boolean> } | null>(null)
  const app = createApp({ render: () => h(AnnotationWorkspace, {
    ref: workspace, entryId, devices, mode, query: query.value, signal, getGameMacroConfig, report, reportSceneGraph,
    reportBurstPanel, openImageCompare, openShapeTolerance, reportShapeMask, reportShapeRecognition, reportLiveSurface, reportWorkbenchDetails, reportAssetToolbar, reportAssetTree,
    reportShapeTree, reportRecognitionTree, reportShapeInspector, reportScreenshotSurface,
  }) })
  app.mount(host)
  return {
    flush: async () => await workspace.value?.flush() ?? true,
    setQuery: value => { if (!signal.aborted) query.value = value },
    unmount: () => { app.unmount() },
  }
}

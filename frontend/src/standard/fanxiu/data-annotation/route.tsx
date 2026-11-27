import React, { lazy, Suspense, useCallback, useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import { createPortal } from 'react-dom'
import { fetchDevices, type Device } from '@/api/deviceEntries'
import { errorMessage } from '@/api/httpErrors'
import type { AccountSession } from '@/features/account/accountSession'
import type { ReactRouteServices, RouteNavigation } from '@/router/reactRoute'
import { compatibilityHref } from '@/router/resolveCompatibility'
import { createAnnotationFeedback, type AnnotationFeedbackSnapshot } from './annotationFeedback'
import { AnnotationWorkspaceShell } from './AnnotationWorkspaceShell'
import type { AnnotationShellState, AnnotationShellTarget } from './annotationShell'
import { AnnotationToolbar } from './AnnotationToolbar'
import type { AnnotationBurstPanel, AnnotationControls, AnnotationImageCompare, AnnotationMode, AnnotationSceneGraph, AnnotationWorkspaceHandle } from './annotationControls'
import { loadGameMacroConfig, normalizeGameMacroConfig, saveGameMacroConfig, type GameMacroConfig } from './gameMacroConfig'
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
import './annotationRoute.css'

const deviceKey = 'fanxiu.gameWindow2.entryId'
const windowKey = 'fanxiu.gameWindow2.windowKey'
const SceneRelationPanel = lazy(() => import('./SceneRelationPanel'))
const BurstManagementPanel = lazy(() => import('./BurstManagementPanel'))
const GameMacroSettings = lazy(() => import('./GameMacroSettings'))
const ImageCompareDialog = lazy(() => import('./ImageCompareDialog'))
const ShapeToleranceDialog = lazy(() => import('./ShapeToleranceDialog'))
const ShapeMaskDialog = lazy(() => import('./ShapeMaskDialog'))
const ShapeRecognitionDialogs = lazy(() => import('./ShapeRecognitionDialogs'))
const LiveAnnotationViewport = lazy(() => import('./LiveAnnotationViewport'))
const ScreenshotAnnotationViewport = lazy(() => import('./ScreenshotAnnotationViewport'))
const AnnotationFeedbackView = lazy(() => import('./AnnotationFeedbackView'))
const AnnotationWorkbenchDetails = lazy(() => import('./AnnotationWorkbenchDetails'))
const AnnotationAssetToolbar = lazy(() => import('./AnnotationAssetToolbar'))
const AnnotationAssetTree = lazy(() => import('./AnnotationAssetTree'))
const AnnotationDetailTrees = lazy(() => import('./AnnotationDetailTrees'))
const AnnotationShapeInspector = lazy(() => import('./AnnotationShapeInspector'))

function preferredDevice(devices: Device[]) {
  const mf = devices.find(device => /codepc[_-]mf| mf/i.test(`${device.id} ${device.device_id || ''} ${device.name}`))
  if (mf) return mf.id
  let saved: string | null = null
  try { saved = localStorage.getItem(deviceKey) } catch { /* optional preference */ }
  return devices.find(device => device.id === saved)?.id ?? devices[0]?.id ?? ''
}

export default function AnnotationRoute(services: ReactRouteServices) {
  const { account } = services
  const generation = useSyncExternalStore(account.subscribe, account.getGeneration)
  return <AnnotationView key={generation} {...services} />
}

function AnnotationView({ account, route, navigation }: ReactRouteServices) {
  const [devices, setDevices] = useState<Device[] | null>(null)
  const [error, setError] = useState('')
  const [attempt, retry] = useState(0)
  const lastMode = useRef<AnnotationMode>('off')
  const requested = Array.isArray(route.query.entry_id) ? route.query.entry_id[0] : route.query.entry_id
  const selected = devices ? (requested || preferredDevice(devices)) : ''
  const allowed = devices?.some(device => device.id === selected) ?? false

  useEffect(() => {
    const lifetime = new AbortController()
    const generation = account.getGeneration()
    const stop = account.subscribe(() => { if (generation !== account.getGeneration()) lifetime.abort() })
    setError('')
    void fetchDevices(lifetime.signal).then(read => {
      if (!lifetime.signal.aborted) setDevices(read)
    }).catch(reason => { if (!lifetime.signal.aborted) setError(errorMessage(reason)) })
    return () => { stop(); lifetime.abort() }
  }, [account, attempt])

  function choose(entryId: string) {
    if (!devices?.some(device => device.id === entryId)) return
    const next = compatibilityHref({ path: route.path, hash: route.hash,
      query: { ...route.query, entry_id: entryId, window: 'mumu' } })
    if (next !== route.fullPath) navigation.replace(next)
  }

  useEffect(() => {
    if (!allowed) return
    try {
      localStorage.setItem(deviceKey, selected)
      localStorage.setItem(windowKey, 'mumu')
    } catch { /* optional preference */ }
    if (requested !== selected || route.query.window !== 'mumu') choose(selected)
  }, [allowed, selected, route.fullPath])

  function openScheduler() {
    const query = { ...route.query }
    if (allowed) query.entry_id = selected
    else delete query.entry_id
    navigation.push(compatibilityHref({ path: '/fanxiu/kernel-scheduler', query, hash: '' }))
  }

  const toolbar = { devices: devices ?? [], entryId: allowed ? selected : '', choose, openScheduler }
  return <section className="annotation-route">
    {allowed && devices ? <Workspace key={selected} account={account} navigation={navigation} entryId={selected}
      query={route.query} devices={devices} lastMode={lastMode} toolbar={toolbar} /> : <>
      <AnnotationToolbar {...toolbar} controls={null} />
      {error ? <p role="alert">{error} <button type="button" onClick={() => retry(value => value + 1)}>重试</button></p>
        : !devices ? <p role="status">正在读取设备…</p>
        : selected ? <p role="alert">当前账号无法访问指定设备。</p>
        : <p>当前没有可用设备。</p>}
    </>}
  </section>
}

function Workspace({ account, navigation, entryId, devices, query, lastMode, toolbar }: {
  account: AccountSession; navigation: RouteNavigation; entryId: string; devices: Device[]; query: ReactRouteServices['route']['query']
  lastMode: React.MutableRefObject<AnnotationMode>
  toolbar: Omit<React.ComponentProps<typeof AnnotationToolbar>, 'controls' | 'openMacroSettings'>
}) {
  const mounted = useRef<AnnotationWorkspaceHandle | null>(null)
  const latestQuery = useRef(query)
  latestQuery.current = query
  const [shell, setShell] = useState<AnnotationShellState | null>(null)
  const [feedback, setFeedback] = useState<AnnotationFeedbackSnapshot | null>(null)
  const [controls, setControls] = useState<AnnotationControls | null>(null)
  const [sceneGraph, setSceneGraph] = useState<AnnotationSceneGraph | null>(null)
  const [burstPanel, setBurstPanel] = useState<AnnotationBurstPanel | null>(null)
  const [imageCompare, setImageCompare] = useState<AnnotationImageCompare | null>(null)
  const [shapeTolerance, setShapeTolerance] = useState<ShapeToleranceRequest | null>(null)
  const [shapeMask, setShapeMask] = useState<ShapeMaskPanel | null>(null)
  const [shapeRecognition, setShapeRecognition] = useState<ShapeRecognitionPanel | null>(null)
  const [liveSurface, setLiveSurface] = useState<LiveAnnotationSurface | null>(null)
  const [screenshotSurface, setScreenshotSurface] = useState<ScreenshotAnnotationSurface | null>(null)
  const [workbenchDetails, setWorkbenchDetails] = useState<AnnotationWorkbenchDetailsSurface | null>(null)
  const [assetToolbar, setAssetToolbar] = useState<AnnotationAssetToolbarSurface | null>(null)
  const [assetTree, setAssetTree] = useState<AnnotationAssetTreeSurface | null>(null)
  const [shapeTree, setShapeTree] = useState<AnnotationShapeTreeSurface | null>(null)
  const [recognitionTree, setRecognitionTree] = useState<AnnotationRecognitionTreeSurface | null>(null)
  const [shapeInspector, setShapeInspector] = useState<ShapeInspectorSurface | null>(null)
  const [macroSettingsOpen, setMacroSettingsOpen] = useState(false)
  const [macroConfig, setMacroConfig] = useState(loadGameMacroConfig)
  const macroConfigRef = useRef(macroConfig)
  const [error, setError] = useState('')
  const [attempt, retry] = useState(0)

  useEffect(() => saveGameMacroConfig(macroConfigRef.current), [])

  function updateMacroConfig(patch: Partial<GameMacroConfig>) {
    const next = normalizeGameMacroConfig({ ...macroConfigRef.current, ...patch })
    macroConfigRef.current = next
    saveGameMacroConfig(next)
    setMacroConfig(next)
  }

  useLayoutEffect(() => {
    const lifetime = new AbortController()
    const generation = account.getGeneration()
    const dispose = () => { lifetime.abort(); mounted.current?.unmount(); mounted.current = null }
    const stop = account.subscribe(() => { if (generation !== account.getGeneration()) dispose() })
    setShell(null)
    setFeedback(null)
    const feedback = createAnnotationFeedback(lifetime.signal, snapshot => {
      if (!lifetime.signal.aborted) setFeedback(snapshot)
    })
    setControls(null)
    setSceneGraph(null)
    setBurstPanel(null)
    setImageCompare(null)
    setShapeTolerance(null)
    setShapeMask(null)
    setShapeRecognition(null)
    setLiveSurface(null)
    setScreenshotSurface(null)
    setWorkbenchDetails(null)
    setAssetToolbar(null)
    setAssetTree(null)
    setShapeTree(null)
    setRecognitionTree(null)
    setShapeInspector(null)
    setError('')
    void import('./mountAnnotationWorkspace').then(({ mountAnnotationWorkspace }) => {
      lifetime.signal.throwIfAborted()
      const workspace = mountAnnotationWorkspace({
        entryId, devices, mode: lastMode.current, query: latestQuery.current, signal: lifetime.signal, feedback,
        getGameMacroConfig: () => macroConfigRef.current,
        reportShell: setShell,
        report: snapshot => {
          if (lifetime.signal.aborted) return
          lastMode.current = snapshot.mode
          setControls(snapshot)
        },
        reportSceneGraph: setSceneGraph,
        reportBurstPanel: setBurstPanel,
        openImageCompare: request => {
          if (!lifetime.signal.aborted) setImageCompare(current => current ?? request)
        },
        openShapeTolerance: request => {
          if (!lifetime.signal.aborted) setShapeTolerance(current => current ?? request)
        },
        reportShapeMask: setShapeMask,
        reportShapeRecognition: setShapeRecognition,
        reportLiveSurface: setLiveSurface,
        reportWorkbenchDetails: setWorkbenchDetails,
        reportAssetToolbar: setAssetToolbar,
        reportAssetTree: setAssetTree,
        reportShapeTree: setShapeTree,
        reportRecognitionTree: setRecognitionTree,
        reportShapeInspector: setShapeInspector,
        reportScreenshotSurface: setScreenshotSurface,
      })
      if (lifetime.signal.aborted) { workspace.unmount(); return }
      mounted.current = workspace
    }).catch(reason => { if (!lifetime.signal.aborted) setError(errorMessage(reason)) })
    return () => { stop(); dispose() }
  }, [account, entryId, devices, lastMode, attempt])

  const bindTarget = useCallback((slot: AnnotationShellTarget, node: HTMLDivElement | null) => {
    mounted.current?.bindTarget(slot, node)
  }, [])

  useLayoutEffect(() => { mounted.current?.setQuery(query) }, [query])
  useLayoutEffect(() => navigation.beforeLeave?.(async () => await mounted.current?.flush() ?? true), [navigation])
  return <>
    <AnnotationToolbar {...toolbar} controls={controls} openMacroSettings={() => setMacroSettingsOpen(true)} />
    {error ? <p role="alert">{error} <button type="button" onClick={() => retry(value => value + 1)}>重试</button></p>
      : !controls && <p role="status">正在加载标注工作区…</p>}
    <div className="annotation-editor-host">
      {shell && <AnnotationWorkspaceShell key={attempt} state={shell} bindTarget={bindTarget} />}
    </div>
    {feedback && <Suspense fallback={null}><AnnotationFeedbackView snapshot={feedback} /></Suspense>}
    {liveSurface && createPortal(<Suspense fallback={null}>
      <LiveAnnotationViewport surface={liveSurface} />
    </Suspense>, liveSurface.target)}
    {screenshotSurface && createPortal(<Suspense fallback={null}>
      <ScreenshotAnnotationViewport key={screenshotSurface.imageId} surface={screenshotSurface} />
    </Suspense>, screenshotSurface.target)}
    {workbenchDetails && createPortal(<Suspense fallback={null}>
      <AnnotationWorkbenchDetails surface={workbenchDetails} />
    </Suspense>, workbenchDetails.target)}
    {assetToolbar && createPortal(<Suspense fallback={null}>
      <AnnotationAssetToolbar surface={assetToolbar} />
    </Suspense>, assetToolbar.target)}
    {assetTree && createPortal(<Suspense fallback={null}>
      <AnnotationAssetTree surface={assetTree} />
    </Suspense>, assetTree.target)}
    {(shapeTree || recognitionTree) && <Suspense fallback={null}>
      <AnnotationDetailTrees shape={shapeTree} recognition={recognitionTree} />
    </Suspense>}
    {shapeInspector && createPortal(<Suspense fallback={null}>
      <AnnotationShapeInspector key={JSON.stringify([shapeInspector.imageId, shapeInspector.shapeId])} surface={shapeInspector} />
    </Suspense>, shapeInspector.target)}
    {sceneGraph && createPortal(
      <Suspense fallback={null}><SceneRelationPanel entryId={entryId} graph={sceneGraph} /></Suspense>,
      sceneGraph.target,
    )}
    {burstPanel && <Suspense fallback={null}><BurstManagementPanel panel={burstPanel} /></Suspense>}
    {imageCompare && <Suspense fallback={null}>
      <ImageCompareDialog request={imageCompare} close={() => setImageCompare(null)} />
    </Suspense>}
    {shapeTolerance && <Suspense fallback={null}>
      <ShapeToleranceDialog request={shapeTolerance} close={() => setShapeTolerance(null)} />
    </Suspense>}
    {shapeMask && <Suspense fallback={null}><ShapeMaskDialog panel={shapeMask} /></Suspense>}
    {shapeRecognition && <Suspense fallback={null}><ShapeRecognitionDialogs panel={shapeRecognition} /></Suspense>}
    {macroSettingsOpen && <Suspense fallback={null}>
      <GameMacroSettings config={macroConfig} update={updateMacroConfig} close={() => setMacroSettingsOpen(false)} />
    </Suspense>}
  </>
}

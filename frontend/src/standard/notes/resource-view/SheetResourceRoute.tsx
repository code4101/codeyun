import React, { useEffect, useRef, useState, useSyncExternalStore } from 'react'
import type { ReactRouteServices } from '@/router/reactRoute'
import { resolveUiPresentation, stripStandalonePrefix } from '@/router/uiPresentation'
import { NoteSheetGrid } from '../components/NoteSheetGrid'
import type { NoteSheetGridHandle, NoteSheetGridSync } from '../components/noteSheetGridContract'
import { useSheetFlushGuard } from '../components/useSheetFlushGuard'
import { normalizeWorkbookView } from '../workbook-view/workbookTarget'
import '../sheets-manager/workbookWorkspace.css'
import './sheetResourcePage.css'
import { SheetAccessPanel } from './SheetAccessPanel'

export default function SheetResourceRoute(services: ReactRouteServices) {
  const { account, route } = services
  const generation = useSyncExternalStore(account.subscribe, account.getGeneration)
  const id = Number(route.params.sheetId)
  const independent = stripStandalonePrefix(route.path).startsWith('/kq5034/')
  if (!Number.isSafeInteger(id) || id < 1) return <main className="sheet-resource-page react-sheet-resource">
    <p role="alert">工作表地址无效</p>
  </main>
  return <SheetResource key={`${generation}:${independent}:${id}`} {...services} id={id} independent={independent} />
}

function parentLink(sheet: NoteSheetGridSync | null, query: ReactRouteServices['route']['query'], independent: boolean) {
  if (!sheet) return undefined
  const workbook = sheet.parentWorkbookId ?? (sheet.workbookItems.length === 1 ? sheet.workbookItems[0].id : null)
  if (!workbook) return undefined
  const view = normalizeWorkbookView(query.view ?? query.mode ?? query.sheetView)
  const params = new URLSearchParams({ sheet: String(sheet.id) })
  if (typeof query.ui === 'string') params.set('ui', query.ui)
  if (view) params.set('view', view)
  return `${independent ? '/kq5034' : ''}/workbook/${workbook}?${params}`
}

function SheetResource({ id, independent, ...services }: ReactRouteServices & { id: number; independent: boolean }) {
  const { navigation, route, account } = services
  const { token } = useSyncExternalStore(account.subscribe, account.getSnapshot)
  const grid = useRef<NoteSheetGridHandle>(null)
  const [sheet, setSheet] = useState<NoteSheetGridSync | null>(null)
  const [denied, setDenied] = useState(false)
  const [missing, setMissing] = useState(false)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const view = normalizeWorkbookView(route.query.view ?? route.query.mode ?? route.query.sheetView)
  const backTo = parentLink(sheet, route.query, independent)
  const { showWorkbench } = resolveUiPresentation(route.query, {
    defaultUi: independent ? 0 : 1, supportsContentOnly: true,
  })
  const title = [sheet?.workbookItems[0]?.title, sheet?.title].filter(Boolean).join('/')
  useEffect(() => {
    const previous = document.title
    const next = title ? title + ' - CodeYun' : 'CodeYun'
    document.title = next
    return () => { if (document.title === next) document.title = previous }
  }, [title])
  useSheetFlushGuard(navigation, grid, setError)

  function retry() {
    setError('')
    setDenied(false)
    setAttempt(value => value + 1)
  }

  useEffect(() => {
    if (!denied || !token) return
    const timer = window.setInterval(() => {
      if (document.visibilityState === 'visible') retry()
    }, 3000)
    return () => window.clearInterval(timer)
  }, [denied, token])

  return <main className="sheet-resource-page react-sheet-resource">
    {error && <p role="alert" className="sheet-workspace-error">{error}</p>}
    {denied ? <SheetAccessPanel services={services} retry={retry} /> : missing
      ? <p role="status" className="sheet-resource-empty">工作表不存在</p>
      : <NoteSheetGrid ref={grid} key={attempt} services={services} sheetId={id}
        independentAttendance={independent} initialWorkspaceView={view} showSheetMenu showUserIdentity
        showBackButton={showWorkbench && !!backTo} backTo={backTo ?? '/notes/sheets'} backLabel="回到工作簿"
        onMissing={target => { if (target === id) { setMissing(true); setSheet(null) } }}
        onLoadError={failure => {
          if (failure.sheetId !== id) return
          if (failure.status === 401 || failure.status === 403) { setSheet(null); setDenied(true) }
          else setError(failure.message || '工作表加载失败')
        }}
        onSheetSync={detail => { if (detail.id === id) { setSheet(detail); setError('') } }} />}
  </main>
}

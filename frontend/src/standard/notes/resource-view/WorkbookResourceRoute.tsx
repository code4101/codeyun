import React, { useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react'
import {
  deleteWorkbook, exportNoteSheet, exportWorkbook, getNoteSheetApiErrorStatus, saveAsWorkbook, updateWorkbook,
  type NoteSheetSummary, type WorkbookDetail,
} from '@/api/noteSheets'
import { errorMessage } from '@/api/httpErrors'
import type { ReactRouteServices } from '@/router/reactRoute'
import { resolveUiPresentation, stripStandalonePrefix } from '@/router/uiPresentation'
import type { NoteSheetGridHandle } from '../components/noteSheetGridContract'
import { useSheetFlushGuard } from '../components/useSheetFlushGuard'
import { WorkbookAccessDialog, type WorkbookAccessTarget } from '../sheets-manager/WorkbookAccessDialog'
import { WorkbookDialog, type WorkbookCommand } from '../sheets-manager/WorkbookControls'
import { downloadWorkbook, WorkbookEditor, type WorkbookPrompt } from '../sheets-manager/WorkbookEditor'
import { WorkbookOperation } from '../sheets-manager/WorkbookOperation'
import { normalizeWorkbookView } from '../workbook-view/workbookTarget'
import { SheetAccessPanel } from './SheetAccessPanel'
import { loadSharedWorkbook } from './workbookResourceLoader'
import '../sheets-manager/workbookWorkspace.css'
import './sheetResourcePage.css'

function positiveId(value: unknown) {
  const id = Number(value)
  return Number.isSafeInteger(id) && id > 0 ? id : null
}

export default function WorkbookResourceRoute(services: ReactRouteServices) {
  const generation = useSyncExternalStore(services.account.subscribe, services.account.getGeneration)
  const { route } = services
  const id = positiveId(route.params.workbookId)
  const independent = stripStandalonePrefix(route.path).startsWith('/kq5034/')
  if (id === null) return <main className="react-sheet-resource"><p role="alert">工作簿地址无效</p></main>
  return <WorkbookResource key={`${generation}:${independent}:${id}`} {...services} id={id} independent={independent} />
}

function WorkbookResource({ id, independent, ...services }: ReactRouteServices & { id: number; independent: boolean }) {
  const { route, navigation, account } = services
  const { token, user } = useSyncExternalStore(account.subscribe, account.getSnapshot)
  const generation = account.getGeneration()
  const grid = useRef<NoteSheetGridHandle>(null)
  const mounted = useRef(true)
  const operating = useRef(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [title, setTitle] = useState('')
  const [denied, setDenied] = useState<'工作表' | '工作簿' | null>(null)
  const [refresh, setRefresh] = useState(0)
  const [legacy, setLegacy] = useState(independent)
  const [access, setAccess] = useState<WorkbookAccessTarget | null>(null)
  const [prompt, setPrompt] = useState<WorkbookPrompt | null>(null)
  const [exportStatus, setExportStatus] = useState<'login' | 'forbidden' | null>(null)
  const requested = positiveId(route.query.sheet)
  const view = normalizeWorkbookView(route.query.view ?? route.query.mode ?? route.query.sheetView)
  const { showWorkbench } = resolveUiPresentation(route.query, { defaultUi: independent ? 0 : 1, supportsContentOnly: true })
  const login = '/login?' + new URLSearchParams({ redirect: route.fullPath })
  const reload = () => setRefresh(value => value + 1)
  const current = useCallback(() => mounted.current && account.getGeneration() === generation, [account, generation])
  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])
  useEffect(() => {
    const previous = document.title
    const next = title ? title + ' - CodeYun' : 'CodeYun'
    document.title = next
    return () => { if (document.title === next) document.title = previous }
  }, [title])
  const sameSheet = useCallback((destination: string) => {
    const target = new URL(destination, window.location.origin)
    const active = new URL(route.fullPath, window.location.origin)
    return target.pathname === active.pathname && target.searchParams.get('sheet') === active.searchParams.get('sheet')
  }, [route.fullPath])
  useSheetFlushGuard(navigation, grid, setError, sameSheet)

  function href(kind: 'workbook' | 'sheet', resourceId: number, declaredLegacy: boolean, sheet?: number | null) {
    const params = new URLSearchParams()
    if (sheet) params.set('sheet', String(sheet))
    if (typeof route.query.ui === 'string') params.set('ui', route.query.ui)
    if (view) params.set('view', view)
    const perf = Array.isArray(route.query.sheetPerf) ? route.query.sheetPerf[0] : route.query.sheetPerf
    if (kind === 'workbook' && perf) params.set('sheetPerf', perf)
    return `${declaredLegacy ? '/kq5034' : ''}/${kind}/${resourceId}${params.size ? '?' + params : ''}`
  }

  function replace(path: string) {
    if (navigation.replaceCurrent) navigation.replaceCurrent(route.fullPath, path)
    else navigation.replace(path)
  }

  function retry() {
    setError('')
    setDenied(null)
    reload()
  }

  useEffect(() => {
    if (!denied || !token) return
    const timer = window.setInterval(() => { if (document.visibilityState === 'visible') retry() }, 3000)
    return () => window.clearInterval(timer)
  }, [denied, token])

  async function execute(operation: () => Promise<void>) {
    if (operating.current || !current()) return false
    operating.current = true
    setBusy(true)
    setError('')
    try {
      await operation()
      return current()
    } catch (failure) {
      if (current()) setError(errorMessage(failure))
      return false
    } finally {
      operating.current = false
      if (current()) setBusy(false)
    }
  }

  async function exportFile(load: () => ReturnType<typeof exportWorkbook>) {
    if (!account.getSnapshot().token) { setExportStatus('login'); return }
    try {
      const result = await load()
      if (current()) downloadWorkbook(result)
    } catch (failure) {
      if (!current()) return
      const status = getNoteSheetApiErrorStatus(failure)
      if (status === 401 || status === 403) setExportStatus(status === 401 ? 'login' : 'forbidden')
      else throw failure
    }
  }

  function workbookCommands(book: WorkbookDetail, isLegacy: boolean): WorkbookCommand[] {
    const commands: WorkbookCommand[] = [{ label: '导出.xlsx', action: () => { void execute(async () => {
      await grid.current?.flush()
      if (current()) await exportFile(() => exportWorkbook(id))
    }) } }]
    if (book.access?.capabilities.can_manage_access) commands.push(
      { label: '重命名', action: () => setPrompt({
        title: '重命名工作簿', defaultValue: book.title, submitLabel: '保存',
        async submit(value) {
          if (value === book.title) return
          await grid.current?.flush()
          if (!current()) return
          await updateWorkbook(id, { title: value })
          if (current()) reload()
        },
      }) },
      { label: '设置权限', action: () => setAccess({ type: 'workbook', id, title: book.title }) },
      { label: '删除工作簿', danger: true, action: () => setPrompt({
        title: '删除工作簿', submitLabel: '移入回收站',
        description: `工作簿“${book.title}”和其中未被其它工作簿引用的工作表将移入回收站。`,
        async submit() {
          await grid.current?.flush()
          if (!current()) return
          await deleteWorkbook(id)
          if (current()) navigation.push('/notes/sheets')
        },
      }) },
    )
    for (const mode of ['template', 'duplicate'] as const) {
      const label = mode === 'template' ? '模版' : '副本'
      commands.push({ label: '另存为' + label, action: () => setPrompt({
        title: '另存为' + label, defaultValue: book.title + ' ' + label, submitLabel: '创建',
        async submit(value) {
          await grid.current?.flush()
          if (!current()) return
          const next = await saveAsWorkbook(id, { title: value, mode })
          if (current()) navigation.push(href('workbook', next.id, isLegacy, next.sheets[0]?.id))
        },
      }) })
    }
    return commands
  }

  return <main className="react-sheet-resource react-workbook-resource">
    {error && !prompt && <p role="alert" className="sheet-workspace-error">{error}</p>}
    {denied ? <SheetAccessPanel services={services} retry={retry} resource={denied} /> : <WorkbookEditor
      services={services} id={id} sheet={requested?.toString()} refresh={refresh} grid={grid} current={current}
      selectSheet={value => navigation.push(href('workbook', id, legacy, positiveId(value)))}
      openWorkbook={(book, sheet) => navigation.push(book ? href('workbook', book, legacy, positiveId(sheet)) : '/notes/sheets')}
      workbookCommands={workbookCommands} openAccess={setAccess} openPrompt={setPrompt}
      execute={execute} busy={busy} hidden={false}
      resource={{
        load: stillCurrent => loadSharedWorkbook(id, requested, independent, stillCurrent, (kind, target, sheet) => {
          if (stillCurrent()) replace(href(kind, target, false, sheet))
        }),
        ready: (book, selected, isLegacy) => {
          setTitle([selected?.title, book.title].filter(Boolean).join(' - '))
          setLegacy(isLegacy)
          if (selected && selected.id !== requested) replace(href('workbook', book.id, isLegacy, selected.id))
        },
        denied: kind => { setTitle(''); setDenied(kind); setPrompt(null); setAccess(null) },
        link: (sheet, kind, isLegacy) => kind === 'sheet' && sheet && !isLegacy
          ? href('sheet', sheet, false) : href('workbook', id, isLegacy, sheet),
        exportSheet: (sheet: NoteSheetSummary) => exportFile(() => exportNoteSheet(sheet.id, { workbookId: id })),
        view, showWorkbench, identity: user ? <span className="workbook-resource-identity">{user.nickname || user.username}</span>
          : <a className="workbook-resource-identity" href={navigation.resolve(login)}>登录</a>,
      }} />}
    {access && <WorkbookAccessDialog key={`${access.type}:${access.id}`} target={access} current={current}
      close={() => setAccess(null)} beforeSave={async () => { await grid.current?.flush() }} saved={reload} />}
    {prompt && <WorkbookOperation prompt={prompt} close={() => setPrompt(null)} execute={execute} busy={busy} failure={error} />}
    {exportStatus && <WorkbookDialog title={exportStatus === 'login' ? '登录后导出' : '无法导出'}
      busy={false} close={() => setExportStatus(null)} onSubmit={event => {
        event.preventDefault()
        if (exportStatus === 'login') navigation.push(login)
        setExportStatus(null)
      }}>
      <p>{exportStatus === 'login' ? '请登录有导出权限的账号，登录后返回当前表格。'
        : `当前账号 ${user?.username || '已登录账号'} 无导出权限，请找管理员申请。`}</p>
      <footer><button type="button" onClick={() => setExportStatus(null)}>取消</button>
        <button type="submit">{exportStatus === 'login' ? '去登录' : '知道了'}</button></footer>
    </WorkbookDialog>}
  </main>
}

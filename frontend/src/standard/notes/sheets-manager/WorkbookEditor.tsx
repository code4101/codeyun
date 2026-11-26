import React, { useCallback, useEffect, useRef, useState, type RefObject } from 'react'
import {
  createNoteSheet, deleteNoteSheet, exportNoteSheet, fetchNoteSheet, fetchWorkbook,
  getNoteSheetApiErrorStatus, removeSheetFromWorkbook, reorderWorkbookSheets, updateNoteSheet,
  type NoteSheetDetail, type NoteSheetSummary, type WorkbookDetail,
} from '@/api/noteSheets'
import { errorMessage } from '@/api/httpErrors'
import type { ReactRouteServices } from '@/router/reactRoute'
import { buildCodeyunUrlVariant, CODEYUN_PUBLIC_HOST, copyTextToClipboard, openUrlInNewWindow } from '@/utils/codeyunLinks'
import { NoteSheetGrid } from '../components/NoteSheetGrid'
import type { NoteSheetGridHandle } from '../components/noteSheetGridContract'
import { WorkbookMenu, WorkbookTabs, type WorkbookCommand, type WorkbookPopup } from './WorkbookControls'
import type { WorkbookAccessTarget } from './WorkbookAccessDialog'
import { positiveId, workbookHref } from './workbookWorkspaceState'

export interface WorkbookPrompt {
  title: string
  description?: string
  defaultValue?: string
  submitLabel: string
  submit: (value: string) => Promise<void>
}

export function downloadWorkbook({ blob, filename }: { blob: Blob; filename: string }) {
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  anchor.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 0)
}

export function workbookLinkCommands(href: string): WorkbookCommand[] {
  return [
    { label: '复制链接', action: () => { void copyTextToClipboard(new URL(href, window.location.origin).href) } },
    { label: '在当前域名打开', action: () => openUrlInNewWindow(href) },
    { label: `在 ${CODEYUN_PUBLIC_HOST} 打开`, action: () => {
      const target = buildCodeyunUrlVariant(href, 'public')
      if (target) openUrlInNewWindow(target)
    } },
  ]
}

interface EditorProps {
  services: ReactRouteServices
  id: number
  sheet?: string
  refresh: number
  grid: RefObject<NoteSheetGridHandle | null>
  current: () => boolean
  selectSheet: (sheet?: string) => void
  openWorkbook: (id: number | null, sheet?: string) => void
  workbookCommands: WorkbookCommand[] | ((detail: WorkbookDetail, independent: boolean) => WorkbookCommand[])
  openAccess: (target: WorkbookAccessTarget) => void
  openPrompt: (prompt: WorkbookPrompt) => void
  changed?: () => void
  execute: (operation: () => Promise<void>) => Promise<boolean>
  busy: boolean
  hidden: boolean
  resource?: {
    load: (stillCurrent: () => boolean) => Promise<WorkbookResourceRead | null>
    ready: (book: WorkbookDetail, selected: NoteSheetSummary | undefined, independent: boolean) => void
    denied: (kind: '工作簿' | '工作表') => void
    link: (sheet: number | null, kind: 'sheet' | 'workbook', independent: boolean) => string
    exportSheet: (sheet: NoteSheetSummary) => Promise<void>
    showWorkbench: boolean
    identity?: React.ReactNode
    view: 'sheet' | 'lookup' | null
  }
}

export type WorkbookResourceRead = {
  book: WorkbookDetail
  independent: boolean
  initialDetail?: NoteSheetDetail | null
}

function readable(detail: WorkbookDetail) {
  if (detail.access?.capabilities.can_read === false) return []
  return detail.sheets.filter(sheet => sheet.access?.capabilities.can_read !== false)
}

export function WorkbookEditor({
  services, id, sheet, refresh, grid, current, selectSheet, openWorkbook,
  workbookCommands, openAccess, openPrompt, changed, execute, busy, hidden, resource,
}: EditorProps) {
  const [book, setBook] = useState<WorkbookDetail | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)
  const [popup, setPopup] = useState<WorkbookPopup | null>(null)
  const [context, setContext] = useState<Omit<WorkbookResourceRead, 'book'> | null>(null)
  const resourceRef = useRef(resource)
  resourceRef.current = resource
  const dismiss = useCallback(() => setPopup(null), [])
  const mounted = useRef(true)
  const request = useRef(0)
  const active = useRef<number | null>(null)
  const gridAction = useRef<{ id: number; command: 'configure' | 'hideEmptyColumns' | 'detectOptionFilters' } | null>(null)

  const reload = useCallback(async () => {
    const ticket = ++request.current
    const stillCurrent = () => ticket === request.current && mounted.current && current()
    if (!current()) return null
    setLoading(true)
    setError('')
    try {
      const adapter = resourceRef.current
      const read = adapter ? await adapter.load(stillCurrent) : null
      const response = adapter ? read?.book : await fetchWorkbook(id)
      if (!stillCurrent()) return null
      if (!response || response.access?.capabilities.can_read === false) {
        setBook(null)
        if (response?.access?.capabilities.can_read === false) adapter?.denied('工作簿')
        setError('工作簿不存在或无访问权限')
        return null
      }
      setContext(read ? { independent: read.independent, initialDetail: read.initialDetail } : null)
      setBook(response)
      return response
    } catch (error) {
      if (ticket !== request.current || !mounted.current || !current()) return null
      const status = getNoteSheetApiErrorStatus(error)
      if (status === 401 || status === 403) {
        setBook(null)
        resourceRef.current?.denied('工作簿')
      }
      setError(status === 403 ? '没有访问该工作簿的权限' : errorMessage(error))
      return null
    } finally {
      if (ticket === request.current && mounted.current && current()) setLoading(false)
    }
  }, [id, current])

  useEffect(() => {
    mounted.current = true
    void reload()
    return () => { mounted.current = false; request.current += 1 }
  }, [reload, refresh, retry])

  const sheets = book ? readable(book) : []
  const selected = sheets.find(item => item.id === positiveId(sheet)) ?? sheets[0]
  const selectedId = selected?.id ?? null
  useEffect(() => { active.current = selectedId }, [selectedId])
  useEffect(() => {
    if (book && resource) resource.ready(book, selected, !!context?.independent)
  }, [book, resource, selected, context])

  async function updateAfterChange(preferred?: number) {
    if (!mounted.current || !current()) return
    const detail = await reload()
    if (!detail || !mounted.current || !current()) return
    const available = readable(detail)
    const next = [preferred, active.current, available[0]?.id].find(candidate => available.some(item => item.id === candidate))
    selectSheet(next == null ? undefined : String(next))
    changed?.()
  }

  function navigateFromGrid(path: string) {
    if (resource) {
      services.navigation.push(path)
      return
    }
    const url = new URL(path, window.location.origin)
    const result = /^\/workbook\/(\d+)$/.exec(url.pathname)
    if (result) openWorkbook(Number(result[1]), url.searchParams.get('sheet') ?? undefined)
    else if (url.pathname === '/notes/sheets') openWorkbook(null)
    else services.navigation.push(path)
  }

  function select(id: string) {
    if (selectedId === Number(id)) return
    void execute(async () => {
      await grid.current?.flush()
      if (current()) selectSheet(id)
    })
  }

  function move(source: string, before: string) {
    if (!book?.access?.capabilities.can_edit_config || source === before || sheets.length !== book.sheets.length) return
    const ids = sheets.map(item => String(item.id)).filter(id => id !== source)
    const index = ids.indexOf(before)
    if (index < 0 || !sheets.some(item => String(item.id) === source)) return
    ids.splice(index, 0, source)
    void execute(async () => {
      await grid.current?.flush()
      if (!current()) return
      const detail = await reorderWorkbookSheets(id, { sheet_ids: ids.map(Number) })
      if (current() && mounted.current) setBook(detail)
    })
  }

  function runGridAction(id: number, command: 'configure' | 'hideEmptyColumns' | 'detectOptionFilters') {
    if (id === active.current) {
      grid.current?.[command]()
      return
    }
    gridAction.current = { id, command }
    void execute(async () => {
      await grid.current?.flush()
      if (current()) selectSheet(String(id))
    }).then(success => { if (!success) gridAction.current = null })
  }

  function renameSheet(item: NoteSheetSummary) {
    openPrompt({
      title: '重命名工作表', defaultValue: item.title, submitLabel: '保存',
      async submit(title) {
        if (title === item.title) return
        await grid.current?.flush()
        if (!current()) return
        if (item.id === active.current && grid.current) await grid.current.rename(title)
        else {
          await updateNoteSheet(item.id, { title, base_version: item.version }, { workbookId: id })
          await updateAfterChange(item.id)
        }
      },
    })
  }

  function duplicateSheet(item: NoteSheetSummary) {
    openPrompt({
      title: '复制工作表', defaultValue: `${item.title} 副本`, submitLabel: '创建',
      async submit(title) {
        await grid.current?.flush()
        if (!current()) return
        const source = await fetchNoteSheet(item.id, { workbookId: id })
        if (!source) throw new Error('工作表不存在或不可访问')
        if (!current()) return
        const duplicate = await createNoteSheet({ title, workbook_id: id, document_json: source.document_json })
        await updateAfterChange(duplicate.id)
      },
    })
  }

  function removeSheet(item: NoteSheetSummary, removeFromAll: boolean) {
    openPrompt({
      title: removeFromAll ? '删除工作表' : '移出工作簿',
      description: removeFromAll ? `工作表“${item.title}”将移入回收站。` : `将“${item.title}”从当前工作簿移出，工作表仍然保留。`,
      submitLabel: removeFromAll ? '移入回收站' : '确认移出',
      async submit() {
        await grid.current?.flush()
        if (!current()) return
        if (removeFromAll) await deleteNoteSheet(item.id)
        else await removeSheetFromWorkbook(id, item.id)
        await updateAfterChange()
      },
    })
  }

  function bookMenu(): WorkbookCommand[] {
    if (!book) return []
    const commands = [
      ...(typeof workbookCommands === 'function' ? workbookCommands(book, !!context?.independent) : workbookCommands),
      ...workbookLinkCommands(resource?.link(selectedId, 'workbook', !!context?.independent) ?? workbookHref(id, selectedId)),
    ]
    if (canEditWorkbook) commands.push(createSheet, { label: '名称管理器', action: () => grid.current?.definedNames() })
    return commands
  }

  // Commands carry the resolved record from the authorized workbook response.
  const canEditWorkbook = book?.access?.capabilities.can_edit_config === true
  const canManageBook = book?.access?.capabilities.can_manage_access === true
  const createSheet: WorkbookCommand = { label: '新建工作表', action: () => {
    openPrompt({ title: '新建工作表', defaultValue: '未命名工作表', submitLabel: '创建', async submit(title) {
      await grid.current?.flush()
      if (!current()) return
      const detail = await createNoteSheet({ title, workbook_id: id })
      await updateAfterChange(detail.id)
    } })
  } }

  function sheetCommands(item: NoteSheetSummary): WorkbookCommand[] {
    const canEdit = item.access?.capabilities.can_edit_config === true
    const canManage = item.access?.capabilities.can_manage_access === true
    const commands: WorkbookCommand[] = canEditWorkbook ? [createSheet] : []
    if (canEdit) commands.push({ label: '重命名', action: () => renameSheet(item) })
    if (canEdit && canEditWorkbook) commands.push({ label: '复制工作表', action: () => duplicateSheet(item) })
    commands.push({ label: '导出.xlsx', action: () => { void execute(async () => {
      if (item.id === active.current) await grid.current?.flush()
      if (!current()) return
      if (resource) return resource.exportSheet(item)
      const result = await exportNoteSheet(item.id, { workbookId: id })
      if (current()) downloadWorkbook(result)
    }) } })
    if (canEdit) commands.push(
      { label: '设置表格', action: () => runGridAction(item.id, 'configure') },
      { label: '隐藏空列', action: () => runGridAction(item.id, 'hideEmptyColumns') },
      { label: '识别选项筛选', action: () => runGridAction(item.id, 'detectOptionFilters') },
    )
    if (canManage) commands.push({ label: '设置权限', action: () => openAccess({ id: item.id, type: 'sheet', title: item.title }) })
    commands.push(...workbookLinkCommands(resource?.link(item.id, 'sheet', !!context?.independent) ?? workbookHref(id, item.id)))
    if (canManage && canManageBook && sheets.length > 1) commands.push({ label: '移出工作簿', danger: true, action: () => removeSheet(item, false) })
    if (canManage) commands.push({ label: '删除工作表', danger: true, action: () => removeSheet(item, true) })
    return commands
  }

  return <section className="workbook-editor" hidden={hidden} aria-busy={loading || busy}>
    {book && resource?.showWorkbench !== false && <div className="workbook-resource-header">
      <button type="button" className="workbook-resource-title" aria-label={`${book.title} 工作簿操作`}
        onClick={event => { const rect = event.currentTarget.getBoundingClientRect(); setPopup({ x: rect.left, y: rect.bottom, commands: bookMenu() }) }}
        onContextMenu={event => { event.preventDefault(); setPopup({ x: event.clientX, y: event.clientY, commands: bookMenu() }) }}>{book.title}</button>
      <WorkbookTabs label="工作表标签" active={String(selectedId ?? '')} busy={busy} select={select} move={move}
        tabs={sheets.map(item => ({ id: String(item.id), title: item.title, movable: canEditWorkbook && sheets.length === book.sheets.length, menu: sheetCommands(item) }))} />
      {!sheets.length && canEditWorkbook && <button type="button" onClick={createSheet.action}>＋ 新建工作表</button>}
      {resource?.identity}
    </div>}
    {popup && <WorkbookMenu popup={popup} dismiss={dismiss} />}
    {error && <div className="sheet-workspace-error" role="alert">{error} <button type="button" onClick={() => setRetry(value => value + 1)}>重试</button></div>}
    {!book && loading && <p className="workbook-status" role="status">正在打开工作簿…</p>}
    {book && !loading && !selected && <p className="workbook-status">没有可访问的工作表</p>}
    {book && selected && <NoteSheetGrid
      ref={grid} services={services} workbookId={id} workbookTitle={book.title} sheetId={selected.id}
      independentAttendance={context?.independent} initialWorkspaceView={resource?.view}
      initialDetail={context?.initialDetail?.id === selected.id ? context.initialDetail : undefined}
      showSheetMenu={resource ? !resource.showWorkbench : undefined} showUserIdentity={resource ? !resource.showWorkbench : undefined}
      accessCapabilities={selected.access?.capabilities} onNavigate={navigateFromGrid}
      onMissing={() => { setError('工作表不存在或已删除'); void reload() }}
      onLoadError={detail => {
        if (detail.sheetId !== selected.id) return
        if (resource && (detail.status === 401 || detail.status === 403)) resource.denied('工作表')
        else setError(detail.message || '加载工作表失败')
      }}
      onSheetSync={detail => {
        setError('')
        setContext(previous => previous?.initialDetail?.id === detail.id
          ? { ...previous, initialDetail: null } : previous)
        setBook(previous => previous && ({ ...previous, sheets: previous.sheets.map(item => item.id === detail.id
          ? { ...item, title: detail.title, version: detail.version, updated_at: detail.updatedAt } : item) }))
        if (gridAction.current?.id === detail.id) {
          const { command } = gridAction.current
          gridAction.current = null
          grid.current?.[command]()
        }
      }} />}
  </section>
}

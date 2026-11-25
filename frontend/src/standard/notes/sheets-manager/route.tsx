import React, { useCallback, useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import {
  createWorkbook, deleteWorkbook, exportWorkbook, fetchWorkbooks, getNoteSheetApiErrorStatus, saveAsWorkbook, updateWorkbook,
  type WorkbookSummary,
} from '@/api/noteSheets'
import { errorMessage } from '@/api/httpErrors'
import { createDockLayout, openDockTool, restoreDockLayout } from '@/components/docking/dockLayout'
import { ReaderSettingsPanel } from '@/features/reader/ReaderSettingsPanel'
import { LIBRARY_READER_THEME_OPTIONS, type LibraryReaderTheme } from '@/features/reader/readerThemeOptions'
import type { ReactRouteServices } from '@/router/reactRoute'
import type { NoteSheetGridHandle } from '../components/noteSheetGridContract'
import { useSheetFlushGuard } from '../components/useSheetFlushGuard'
import { WorkbookAccessDialog, type WorkbookAccessTarget } from './WorkbookAccessDialog'
import { WorkbookDialog, WorkbookMenu, WorkbookTabs, type WorkbookCommand, type WorkbookPopup } from './WorkbookControls'
import { WorkbookDock, WorkbookScroll, workbookDockTools } from './WorkbookDock'
import { downloadWorkbook, WorkbookEditor, type WorkbookPrompt } from './WorkbookEditor'
import {
  accessRoleLabel, canManageWorkbook, formatWorkbookDate, matchesWorkbook, positiveId,
  readPreference, workbookFilters, workbookHref, writePreference, type WorkbookFilter, type WorkbookSelection,
} from './workbookWorkspaceState'
import '@/features/reader/readerTheme.css'
import './workbookWorkspace.css'

export default function SheetManagerRoute(services: ReactRouteServices) {
  const { account } = services
  const { token, user, profileFailed } = useSyncExternalStore(account.subscribe, account.getSnapshot)
  if (!token) return null
  if (!user && !profileFailed) return <p className="workbook-status" role="status">正在准备工作簿…</p>
  return <SheetManager key={`${account.getGeneration()}:${user?.id ?? ''}`} services={services} generation={account.getGeneration()} userId={user?.id ?? null} />
}

const libraryTab = 'library'
const settingsTab = 'view:settings'

function signedInTheme(key: string | null): LibraryReaderTheme {
  try {
    const saved = key && localStorage.getItem(`${key}:theme`)
    return LIBRARY_READER_THEME_OPTIONS.find(option => option.value === saved)?.value ?? 'standard'
  } catch { return 'standard' }
}

function SheetManager({ services, generation, userId }: { services: ReactRouteServices; generation: number; userId: number | null }) {
  const { account, navigation, route } = services
  const key = userId == null ? null : `codeyun.sheets:${userId}`
  const dockKey = key && `${key}:dock`
  const keyTabs = key && `${key}:tabs`
  const keySelection = key && `${key}:selection`
  const [layout, setLayout] = useState(() => restoreDockLayout(workbookDockTools, dockKey && readPreference(dockKey)))
  const [theme, setTheme] = useState(() => signedInTheme(key))
  const [tabs, setTabs] = useState<number[]>([])
  const [activeId, setActiveId] = useState<number | null>(null)
  const [settings, setSettings] = useState(false)
  const [sheetByWorkbook, setSheetByWorkbook] = useState<NonNullable<WorkbookSelection['sheets']>>({})
  const [books, setBooks] = useState<WorkbookSummary[]>([])
  const [search, setSearch] = useState('')
  const [filter, setFilter] = useState<WorkbookFilter>('all')
  const [busy, setBusy] = useState(false)
  const [ready, setReady] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [refresh, setRefresh] = useState(0)
  const [popup, setPopup] = useState<WorkbookPopup | null>(null)
  const [prompt, setPrompt] = useState<WorkbookPrompt | null>(null)
  const [access, setAccess] = useState<WorkbookAccessTarget | null>(null)
  const grid = useRef<NoteSheetGridHandle>(null)
  const latestRoute = useRef(route)
  const lastAddress = useRef('')
  const displayedAddress = useRef(route.fullPath)
  const loadSequence = useRef(0)
  const pending = useRef(false)
  const mounted = useRef(true)
  const current = useCallback(() => mounted.current && account.getGeneration() === generation, [account, generation])
  const dismissMenu = useCallback(() => setPopup(null), [])
  const closeAccess = useCallback(() => setAccess(null), [])
  const skipAddressSync = useCallback((destination: string) => destination === lastAddress.current, [])
  useSheetFlushGuard(navigation, grid, setError, skipAddressSync)

  useLayoutEffect(() => { latestRoute.current = route }, [route])
  useEffect(() => { if (dockKey) writePreference(dockKey, layout) }, [dockKey, layout])
  useEffect(() => {
    if (!key) return
    try { localStorage.setItem(`${key}:theme`, theme) } catch { /* 当前页面仍可切换。 */ }
  }, [key, theme])
  useEffect(() => {
    if (ready && keyTabs) writePreference(keyTabs, tabs)
  }, [ready, keyTabs, tabs])
  useEffect(() => {
    if (ready && keySelection) writePreference(keySelection, {
      active: settings ? settingsTab : String(activeId ?? libraryTab), workbook: activeId, sheets: sheetByWorkbook,
    })
  }, [ready, keySelection, settings, activeId, sheetByWorkbook])

  const load = useCallback(async (): Promise<WorkbookSummary[] | undefined> => {
    const ticket = ++loadSequence.current
    if (!current()) return
    setLoading(true)
    try {
      const result = (await fetchWorkbooks()).filter(item => item.access?.capabilities.can_read !== false)
      if (ticket !== loadSequence.current || !current()) return
      setBooks(result)
      return result
    } catch (error) {
      if (ticket !== loadSequence.current || !current()) return
      if ([401, 403].includes(getNoteSheetApiErrorStatus(error) ?? 0)) setBooks([])
      setError(`加载工作簿失败：${errorMessage(error)}`)
    } finally {
      if (ticket === loadSequence.current && current()) setLoading(false)
    }
  }, [current])

  const initialize = useCallback(async () => {
    const result = await load()
    if (!result || !current()) return
    const query = latestRoute.current.query
    const explicit = positiveId(query.workbook)
    const savedTabs = keyTabs ? readPreference(keyTabs) : null
    const savedSelection = keySelection ? readPreference(keySelection) as WorkbookSelection | null : null
    const allowedIds = new Set(result.map(book => book.id))
    const opened = (Array.isArray(savedTabs) ? [...new Set(savedTabs)] : []).filter((id): id is number => allowedIds.has(id))
    const saved = positiveId(savedSelection?.workbook)
    const active = explicit != null && allowedIds.has(explicit) ? explicit : explicit == null && saved != null && opened.includes(saved) ? saved : null
    if (active != null && !opened.includes(active)) opened.push(active)
    const sheets = Object.fromEntries(opened.map(id => [id, typeof savedSelection?.sheets?.[id] === 'string' ? savedSelection.sheets[id] : undefined]))
    if (active != null && explicit === active && typeof query.sheet === 'string') sheets[active] = query.sheet
    setTabs(opened)
    setSheetByWorkbook(sheets)
    setActiveId(active)
    setSettings(explicit == null && savedSelection?.active === settingsTab)
    setReady(true)
    if (explicit != null && active == null) setError('工作簿不存在或无访问权限')
    else setError('')
  }, [current, keySelection, keyTabs, load])

  useEffect(() => {
    mounted.current = true
    void initialize()
    return () => { mounted.current = false; loadSequence.current += 1 }
  }, [initialize])

  const activeBook = books.find(book => book.id === activeId)
  const activeSheet = activeId != null ? sheetByWorkbook[activeId] : undefined
  const visibleBooks = books.filter(book => matchesWorkbook(book, userId, filter, search))
  // A revoked or removed workbook is dropped before React can render its document.
  useEffect(() => {
    if (activeId != null && !activeBook && !loading) setActiveId(null)
    if (loading) return
    setTabs(items => items.every(id => books.some(book => book.id === id)) ? items : items.filter(id => books.some(book => book.id === id)))
  }, [activeId, activeBook, books, loading])

  async function execute(operation: () => Promise<void>) {
    if (!current() || pending.current) return false
    pending.current = true
    setBusy(true)
    setError('')
    try { await operation(); return true }
    catch (error) {
      if (current()) setError(getNoteSheetApiErrorStatus(error) === 409 ? '工作表已有新版本，请刷新并合并本地修改后重试' : errorMessage(error))
      return false
    } finally {
      pending.current = false
      if (current()) setBusy(false)
    }
  }

  function syncAddress(id: number | null, sheet?: string) {
    const next = new URL(latestRoute.current.fullPath, window.location.origin)
    if (id != null) next.searchParams.set('workbook', String(id))
    else next.searchParams.delete('workbook')
    if (id != null && sheet !== undefined) next.searchParams.set('sheet', sheet)
    else next.searchParams.delete('sheet')
    const path = next.pathname + next.search + next.hash
    lastAddress.current = path
    if (path !== latestRoute.current.fullPath) navigation.replace(path)
  }

  useEffect(() => {
    if (!ready || lastAddress.current) return
    syncAddress(activeId, activeSheet)
  })

  useEffect(() => {
    if (displayedAddress.current === route.fullPath) return
    displayedAddress.current = route.fullPath
    if (!ready || route.fullPath === lastAddress.current) return
    lastAddress.current = route.fullPath
    // An address supplied by browser history is also a selection request.
    const id = positiveId(route.query.workbook)
    setSettings(false)
    if (id == null || !books.some(book => book.id === id)) {
      setActiveId(null)
      if (id != null) setError('工作簿不存在或无访问权限')
      return
    }
    setTabs(items => items.includes(id) ? items : [...items, id])
    setActiveId(id)
    const sheet = typeof route.query.sheet === 'string' ? route.query.sheet : undefined
    setSheetByWorkbook(items => ({ ...items, [id]: sheet }))
  }, [route, ready, books])

  function showWorkbook(id: number | null, sheet?: string) {
    setSettings(false)
    if (id != null) {
      setTabs(items => items.includes(id) ? items : [...items, id])
      if (sheet !== undefined) setSheetByWorkbook(items => ({ ...items, [id]: sheet }))
    }
    setActiveId(id)
    syncAddress(id, sheet ?? (id != null ? sheetByWorkbook[id] : undefined))
  }

  function openWorkbook(id: number | null, sheet?: string) {
    void execute(async () => {
      if (id !== activeId || sheet !== undefined) await grid.current?.flush()
      if (!current()) return
      if (id != null && !books.some(book => book.id === id)) {
        const result = await load()
        if (!current()) return
        if (!result?.some(book => book.id === id)) throw new Error('工作簿不存在或无访问权限')
      }
      showWorkbook(id, sheet)
    })
  }

  function selectSheet(sheet?: string) {
    if (activeId == null || !current()) return
    setSheetByWorkbook(items => ({ ...items, [activeId]: sheet }))
    syncAddress(activeId, sheet)
  }

  function closeTab(id: string) {
    if (id === settingsTab) { setSettings(false); return }
    if (id === libraryTab) return
    const numeric = Number(id)
    void execute(async () => {
      if (numeric === activeId) {
        await grid.current?.flush()
        if (!current()) return
        showWorkbook(null)
      }
      setTabs(items => items.filter(item => item !== numeric))
    })
  }

  function moveTab(id: string, before: string) {
    const numeric = Number(id)
    if (!tabs.includes(numeric) || id === before) return
    const arranged = tabs.filter(item => item !== numeric)
    const index = arranged.indexOf(Number(before))
    if (index < 0) return
    arranged.splice(index, 0, numeric)
    setTabs(arranged)
  }

  function refreshCatalog() {
    if (!ready) { void initialize(); return }
    setError('')
    void load()
  }

  function create() {
    setPrompt({
      title: '新建工作簿', defaultValue: '', submitLabel: '创建',
      async submit(title) {
        await grid.current?.flush()
        if (!current()) return
        const result = await createWorkbook({ title })
        if (!current()) return
        setBooks(items => items.some(item => item.id === result.id) ? items : [...items, result])
        showWorkbook(result.id, result.sheets[0] && String(result.sheets[0].id))
        void load()
      },
    })
  }

  function setWorkbookTheme(next: LibraryReaderTheme) {
    setTheme(next)
  }

  function workbookCommands(book: WorkbookSummary, includeExport = false): WorkbookCommand[] {
    const canManage = canManageWorkbook(book)
    const commands: WorkbookCommand[] = []
    if (canManage) commands.push(
      { label: '重命名', action: () => setPrompt({
        title: '重命名工作簿', defaultValue: book.title, submitLabel: '保存',
        async submit(title) {
          if (title === book.title) return
          if (book.id === activeId) await grid.current?.flush()
          if (!current()) return
          const updated = await updateWorkbook(book.id, { title })
          if (!current()) return
          setBooks(items => items.map(item => item.id === book.id ? { ...item, ...updated } : item))
          if (book.id === activeId) setRefresh(value => value + 1)
          void load()
        },
      }) },
      { label: '设置权限', action: () => setAccess({ id: book.id, title: book.title, type: 'workbook' }) },
    )
    if (includeExport) commands.push({ label: '导出.xlsx', action: () => { void execute(async () => {
      if (book.id === activeId) await grid.current?.flush()
      if (!current()) return
      const result = await exportWorkbook(book.id)
      if (current()) downloadWorkbook(result)
    }) } })
    for (const mode of ['template', 'duplicate'] as const) {
      const title = `另存为${mode === 'template' ? '模版' : '副本'}`
      commands.push({ label: title, action: () => setPrompt({
        title, defaultValue: `${book.title} ${mode === 'template' ? '模版' : '副本'}`, submitLabel: '创建',
        async submit(title) {
          await grid.current?.flush()
          if (!current()) return
          const result = await saveAsWorkbook(book.id, { title, mode })
          if (!current()) return
          setBooks(items => items.some(item => item.id === result.id) ? items : [...items, result])
          showWorkbook(result.id, result.sheets[0] && String(result.sheets[0].id))
          void load()
        },
      }) })
    }
    if (canManage) commands.push({
      label: '删除工作簿', danger: true, action: () => setPrompt({
        title: '删除工作簿', submitLabel: '移入回收站',
        description: `工作簿“${book.title}”和其中未被其它工作簿引用的工作表将移入回收站。`,
        async submit() {
          if (book.id === activeId) await grid.current?.flush()
          if (!current()) return
          await deleteWorkbook(book.id)
          if (!current()) return
          if (book.id === activeId) showWorkbook(null)
          setBooks(items => items.filter(item => item.id !== book.id))
          setTabs(items => items.filter(id => id !== book.id))
          void load()
        },
      }),
    })
    return commands
  }

  function openMenu(event: React.MouseEvent<HTMLButtonElement>, commands: WorkbookCommand[]) {
    const box = event.currentTarget.getBoundingClientRect()
    setPopup({ x: box.left, y: box.bottom, commands })
  }

  const currentCommands = activeBook ? workbookCommands(activeBook, true) : []
  const files: WorkbookCommand[] = [
    { label: '新建工作簿', action: create },
    { label: '工作簿库', action: () => openWorkbook(null) },
    { label: '在新窗口打开', disabled: !activeBook, action: () => {
      if (activeBook) window.open(navigation.resolve(workbookHref(activeBook.id, positiveId(activeSheet))), '_blank', 'noopener,noreferrer')
    } },
    ...currentCommands.filter(command => ['重命名', '另存为模版', '另存为副本'].includes(command.label)),
    { label: '回收站', action: () => navigation.push('/notes/trash') },
  ]
  const view: WorkbookCommand[] = [
    ...workbookDockTools.map(tool => ({ label: tool.id === 'files' ? '工作簿侧栏' : tool.title, action: () => {
      setLayout(value => { const next = restoreDockLayout(workbookDockTools, value); openDockTool(next, tool.id); return next })
    } })),
    { label: '打开设置', action: () => setSettings(true) },
    { label: '重置布局', action: () => setLayout(createDockLayout(workbookDockTools)) },
    { label: '刷新工作簿列表', action: refreshCatalog },
  ]

  const explorer = <>
    <div className="explorer-tools">
      <input type="search" aria-label="搜索工作簿" placeholder="搜索工作簿" value={search} onChange={event => setSearch(event.currentTarget.value)} />
      <button type="button" aria-label="新建工作簿" disabled={busy} onClick={create}>＋</button>
    </div>
    <div className="explorer-filters" aria-label="工作簿范围">
      {workbookFilters.map(option => <button type="button" key={option.value}
        aria-pressed={filter === option.value} onClick={() => setFilter(option.value)}>{option.label}</button>)}
    </div>
    <WorkbookScroll className="workbook-explorer-scroll">
      {visibleBooks.length ? <ul role="tree" aria-label="星云表格工作簿">
        {visibleBooks.map(book => <li key={book.id} role="none">
          <button type="button" role="treeitem" disabled={busy} aria-selected={book.id === activeId} title={book.title}
            onClick={() => openWorkbook(book.id)}>{book.title}</button>
        </li>)}
      </ul> : <p className="workbook-status">{loading ? '正在加载…' : '没有匹配的工作簿'}</p>}
    </WorkbookScroll>
  </>
  const details = activeBook ? <WorkbookScroll className="workbook-details">
    <h2>{activeBook.title}</h2>
    <dl><dt>权限</dt><dd>{accessRoleLabel(activeBook.access?.role)}</dd>
      <dt>工作表</dt><dd>{activeBook.sheet_count} 张</dd>
      <dt>更新于</dt><dd>{formatWorkbookDate(activeBook.updated_at)}</dd>
    </dl>
    {currentCommands.filter(command => ['设置权限', '重命名', '另存为副本', '删除工作簿'].includes(command.label)).map(command => (
      <button type="button" key={command.label} className={command.danger ? 'danger' : ''} disabled={busy} onClick={command.action}>{command.label}</button>
    ))}
  </WorkbookScroll> : <p className="workbook-status">打开工作簿后查看信息。</p>

  return <main className={`sheets-workspace library-reader-theme-dialog is-reader-theme-${theme}`} aria-busy={busy}>
    <nav className="workspace-menu" aria-label="工作区菜单">
      <button type="button" aria-haspopup="menu" disabled={busy} onClick={event => openMenu(event, files)}>文件</button>
      <button type="button" aria-haspopup="menu" disabled={busy} onClick={event => openMenu(event, view)}>视图</button>
    </nav>
    <WorkbookDock layout={layout} update={mutate => setLayout(value => {
      const next = restoreDockLayout(workbookDockTools, value)
      mutate(next)
      return next
    })} views={{ files: explorer, details }}>
      <WorkbookTabs label="工作簿标签" active={settings ? settingsTab : String(activeId ?? libraryTab)} busy={busy}
        tabs={[
          { id: libraryTab, title: '工作簿库' },
          ...tabs.flatMap(id => {
            const book = books.find(item => item.id === id)
            return book ? [{ id: String(id), title: book.title, closable: true, movable: true }] : []
          }),
          ...(settings ? [{ id: settingsTab, title: '设置', closable: true }] : []),
        ]}
        select={id => id === settingsTab ? setSettings(true) : openWorkbook(positiveId(id))}
        close={closeTab} move={moveTab} />
      {error && <div className="sheet-workspace-error" role="alert">{error} <button type="button" onClick={refreshCatalog}>重试加载列表</button></div>}
      {settings && <section className="workbook-settings"><ReaderSettingsPanel theme={theme} onTheme={setWorkbookTheme}
        appearanceLabel="工作区外观" themeDescription="设置菜单、资源侧栏和标签页的主题。" /></section>}
      {activeBook && <WorkbookEditor key={activeBook.id} id={activeBook.id} services={services} sheet={activeSheet} refresh={refresh}
        grid={grid} current={current} selectSheet={selectSheet} openWorkbook={openWorkbook} workbookCommands={currentCommands}
        openAccess={setAccess} openPrompt={setPrompt} changed={refreshCatalog} execute={execute} busy={busy} hidden={settings} />}
      {!activeBook && !settings && <WorkbookCatalog items={visibleBooks} loading={loading} empty={books.length === 0} busy={busy}
        resolve={navigation.resolve} create={create} open={openWorkbook} menu={(event, book) => openMenu(event, workbookCommands(book))} />}
    </WorkbookDock>
    <footer className="workspace-status">
      <span>{books.length} 个工作簿 · {books.reduce((total, book) => total + book.sheet_count, 0)} 个工作表</span>
      <span>{activeBook ? accessRoleLabel(activeBook.access?.role) : '工作簿库'}</span>
    </footer>
    {popup && <WorkbookMenu popup={popup} dismiss={dismissMenu} />}
    {access && <WorkbookAccessDialog key={`${access.type}:${access.id}`} target={access} current={current} close={closeAccess}
      beforeSave={async () => { await grid.current?.flush() }}
      saved={() => { refreshCatalog(); setRefresh(value => value + 1) }} />}
    {prompt && <WorkbookOperation prompt={prompt} close={() => setPrompt(null)} execute={execute} busy={busy} failure={error} />}
  </main>
}

function WorkbookCatalog({ items, loading, empty, busy, resolve, create, open, menu }: {
  items: WorkbookSummary[]
  loading: boolean
  empty: boolean
  busy: boolean
  resolve: (path: string) => string
  create: () => void
  open: (id: number) => void
  menu: (event: React.MouseEvent<HTMLButtonElement>, book: WorkbookSummary) => void
}) {
  return <section className="workbook-catalog" aria-busy={loading}>
    <header><h1>星云表格</h1><button type="button" className="primary" disabled={busy} onClick={create}>＋ 新建工作簿</button></header>
    {items.length ? <WorkbookScroll className="workbook-table-scroll">
      <table aria-label="星云表格工作簿文件库">
        <thead><tr>{['工作簿', '权限', '工作表', '更新时间', '操作'].map(label => <th key={label} scope="col">{label}</th>)}</tr></thead>
        <tbody>{items.map(book => <tr key={book.id}>
          <td><a href={resolve(workbookHref(book.id))} title={book.title} onClick={event => {
            if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
            event.preventDefault()
            if (!busy) open(book.id)
          }}><span>#{book.id}</span>{book.title}</a></td>
          <td>{accessRoleLabel(book.access?.role)}</td><td>{book.sheet_count}</td><td>{formatWorkbookDate(book.updated_at)}</td>
          <td><button type="button" aria-haspopup="menu" aria-label={`${book.title} 更多操作`} disabled={busy}
            onClick={event => menu(event, book)}>···</button></td>
        </tr>)}</tbody>
      </table>
    </WorkbookScroll> : <p className="workbook-status" role="status">
      {loading ? '正在加载…' : empty ? '暂无工作簿' : '没有匹配的工作簿'}
    </p>}
  </section>
}

function WorkbookOperation({ prompt, close, execute, busy, failure }: {
  prompt: WorkbookPrompt
  close: () => void
  execute: (operation: () => Promise<void>) => Promise<boolean>
  busy: boolean
  failure: string
}) {
  const [value, setValue] = useState(prompt.defaultValue ?? '')
  const [validation, setValidation] = useState('')
  return <WorkbookDialog title={prompt.title} close={close} busy={busy} onSubmit={event => {
    event.preventDefault()
    const title = value.trim()
    if (prompt.defaultValue !== undefined && !title) { setValidation('名称不能为空'); return }
    void execute(() => prompt.submit(title)).then(success => { if (success) close() })
  }}>
    {prompt.description && <p>{prompt.description}</p>}
    {prompt.defaultValue !== undefined && <label>名称
      <input autoFocus aria-label="名称" disabled={busy} value={value} onChange={event => {
        setValue(event.currentTarget.value)
        setValidation('')
      }} />
    </label>}
    {(validation || failure) && <p role="alert">{validation || failure}</p>}
    <footer><button type="button" disabled={busy} onClick={close}>取消</button>
      <button type="submit" disabled={busy}>{prompt.submitLabel}</button>
    </footer>
  </WorkbookDialog>
}

import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react'
import { createPortal } from 'react-dom'
import {
  applyNoteProgramChannelLocally, buildScanNoteProgramRequest, createDefaultRecentMonthProgram,
  createIncludeAllProgram, noteProgramChannelNeedsCustomFieldsLocally, normalizeNoteProgramChannel,
  type NoteProgramChannel, type NoteRepository,
} from '@/api/noteRepository'
import { noteKey, type NoteNode } from '@/api/noteModel'
import type { HtmlEditorNotice } from '@/components/rich-text/HtmlNoteEditor'
import { BatchNoteEditDialog } from '@/features/notes/components/BatchNoteEditDialog'
import { NoteProgramBar } from '@/features/notes/components/NoteProgramBar'
import { ensureNoteTypePaletteLoaded, getNodeTheme, getNodeTypeConfig, getNoteFormConfig,
  getOrderedNodeTypes, getOrderedNoteForms } from '@/features/notes/nodeConfig'
import { getNoteTypePaletteState, subscribeNoteTypePalette } from '@/features/notes/noteTypePaletteState'
import { formatNoteProgress, parseNoteProgress } from '@/features/notes/noteProgress'
import { formatNoteDateTime } from '@/utils/dateFormat'
import { getStableBadgeStyle } from '@/utils/stableVisualColor'
import { isBootPerfEnabled, markBootPerf } from '@/utils/bootPerf'
import { createNoteSelection, type NoteDetailsState } from './noteDetailsState'
import { freshListQueryCacheAge, listNoteQueryCache } from './listNoteQueryCache'
import { ListNotes, type NoteListRow } from './ListNotes'
import styles from './listNotes.module.css'

markBootPerf('notes-list.module')

export interface DiaryListProps {
  repository: NoteRepository
  details: NoteDetailsState
  owner: string
  token: string | null
  active: boolean
  filterTarget: HTMLElement | null
  workspaceSignal: AbortSignal
  notice: (notice: HtmlEditorNotice) => void
}

const tabId = 'list'
const emptyNotes: NoteNode[] = []
const defaultData = () => createDefaultRecentMonthProgram('start_at')
const now = () => typeof performance !== 'undefined' ? performance.now() : Date.now()

function includesAll(channel: NoteProgramChannel) {
  return channel.default === false && channel.rules.length === 1
    && channel.rules[0]?.action === 'include' && channel.rules[0].matcher.kind === 'all'
}

function toRow(note: NoteNode): NoteListRow {
  const theme = getNodeTheme(note.primary_category ?? note.node_type, note.color, note.note_categories ?? note.note_types)
  const date = new Date(note.start_at)
  const month = note.start_at ? `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}` : ''
  return {
    ...note, key: noteKey(note.id), displayColor: theme.baseColor,
    categoryLabel: note.primary_category ? getNodeTypeConfig(note.primary_category).label : '-',
    noteFormLabel: getNoteFormConfig(note.note_form).label,
    progressLabel: formatNoteProgress(note.completion_progress_expr, parseNoteProgress(note.completion_progress_expr)),
    startAtBadgeStyle: getStableBadgeStyle(month), formattedStartAt: formatNoteDateTime(note.start_at),
  }
}

export default function DiaryListView({ repository, details, owner, token, active, filterTarget, workspaceSignal, notice }: DiaryListProps) {
  const notes = useSyncExternalStore(repository.subscribeTabData, () => {
    const items = repository.getTabNotes(tabId)
    return items.length ? items : emptyNotes
  })
  const [selection] = useState(createNoteSelection)
  const currentNoteId = useSyncExternalStore(selection.subscribe, selection.getNoteId)
  const palette = useSyncExternalStore(subscribeNoteTypePalette, getNoteTypePaletteState)
  const [dataProgram, setDataProgram] = useState(() => normalizeNoteProgramChannel(repository.getTabSession(tabId)?.viewState.dataProgram ?? defaultData()))
  const [viewProgram, setViewProgram] = useState(() => normalizeNoteProgramChannel(repository.getTabSession(tabId)?.viewState.viewProgram ?? createIncludeAllProgram()))
  const [backendExpanded, setBackendExpanded] = useState(false)
  const [frontExpanded, setFrontExpanded] = useState(() => !includesAll(viewProgram))
  const [selected, setSelected] = useState<string[]>([])
  const [batch, setBatch] = useState(false)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(50)
  const [loading, setLoading] = useState(false)
  const [cache] = useState(() => listNoteQueryCache(tabId, owner, token))
  const [perf] = useState(isBootPerfEnabled)
  const appliedProgram = useRef(dataProgram)
  const lifetime = useRef<AbortSignal | null>(null)
  const latestQuery = useRef(0)
  const customFields = noteProgramChannelNeedsCustomFieldsLocally(viewProgram)
  const latestCustomFields = useRef(customFields)
  latestCustomFields.current = customFields
  const rowsMarked = useRef(false)

  useLayoutEffect(() => details.register(tabId, {
    ...selection,
    remove(id) { if (selection.getNoteId() === id) selection.setNoteId('') },
    create(note) { repository.addNoteToTab(tabId, note.id); selection.setNoteId(noteKey(note.id)) },
  }), [details, repository, selection])

  const query = useCallback(async (program: NoteProgramChannel, includeCustomFields: boolean, persist = false, silent = false) => {
    const signal = lifetime.current
    if (!signal || signal.aborted) return false
    const id = ++latestQuery.current
    setLoading(!silent)
    try {
      const normalized = normalizeNoteProgramChannel(program)
      const request = buildScanNoteProgramRequest(normalized, { limit: 1000, include_custom_fields: includeCustomFields, include_edges: false })
      const started = perf ? now() : 0
      const result = await repository.queryNoteProgramForTab(tabId, request, { suppressErrorToast: silent, signal })
      if (!result || signal.aborted || latestQuery.current !== id) return false
      cache.write(request, result.data)
      if (perf) markBootPerf('notes-list.runDataProgram.ready', {
        persist, silent, duration: Math.round((now() - started) * 10) / 10, noteCount: result.data.nodes.length,
      })
      if (persist) {
        appliedProgram.current = normalized
        repository.updateTabViewState(tabId, { dataProgram: normalized })
      }
      return true
    } finally {
      if (!signal.aborted && latestQuery.current === id) setLoading(false)
    }
  }, [repository, cache, perf])

  useEffect(() => {
    const controller = new AbortController()
    const signal = AbortSignal.any([controller.signal, workspaceSignal])
    lifetime.current = signal
    if (!signal.aborted) {
      const hasNotes = repository.getTabNotes(tabId).length > 0
      const include = latestCustomFields.current
      const request = buildScanNoteProgramRequest(appliedProgram.current, { limit: 1000, include_custom_fields: include, include_edges: false })
      const cached = hasNotes ? null : cache.read(request)
      if (cached) {
        repository.applyQueryResponseToTab(tabId, cached.request, cached.data)
        if (perf) markBootPerf('notes-list.cacheHydrated', { noteCount: cached.data.nodes.length, ageMs: Date.now() - cached.savedAt })
      }
      const cacheAgeMs = cached ? Math.max(0, Date.now() - cached.savedAt) : null
      const skipImmediateRefresh = cacheAgeMs !== null && cacheAgeMs <= freshListQueryCacheAge
      if (perf) markBootPerf('notes-list.mounted', {
        hasCachedNotes: hasNotes, hydratedFromCache: Boolean(cached), skipImmediateRefresh, cacheAgeMs, needsCustomFields: include,
      })
      const paletteStarted = perf ? now() : 0
      void ensureNoteTypePaletteLoaded().catch(error => console.warn('Failed to load note category palette:', error)).finally(() => {
        if (perf) markBootPerf('notes-list.palette.ready', { duration: Math.round((now() - paletteStarted) * 10) / 10 })
      })
      if (skipImmediateRefresh) {
        if (perf) markBootPerf('notes-list.refresh.skipped', { cacheAgeMs, freshThresholdMs: freshListQueryCacheAge })
      } else {
        const last = repository.getTabSession(tabId)?.lastQuery as { result?: { include_custom_fields?: boolean } } | null | undefined
        if (!hasNotes || (include && !last?.result?.include_custom_fields)) void query(appliedProgram.current, include, false, Boolean(cached))
      }
    }
    return () => { controller.abort(); lifetime.current = null }
  }, [repository, workspaceSignal, cache, perf, query])

  const filtered = useMemo(() => {
    const started = perf ? now() : 0
    const result = [...applyNoteProgramChannelLocally(notes, viewProgram)].sort((a, b) => b.updated_at - a.updated_at)
    if (perf) markBootPerf('notes-list.filteredNotes.ready', { count: result.length, duration: Math.round((now() - started) * 10) / 10 })
    return result
  }, [notes, viewProgram, perf])
  const visiblePage = Math.min(page, Math.max(1, Math.ceil(filtered.length / pageSize)))
  const pageNotes = useMemo(() => filtered.slice((visiblePage - 1) * pageSize, visiblePage * pageSize), [filtered, visiblePage, pageSize])
  const rows = useMemo(() => {
    const started = perf ? now() : 0
    const visible = pageNotes.map(toRow)
    if (perf) markBootPerf('notes-list.visibleRows.ready', { count: visible.length, duration: Math.round((now() - started) * 10) / 10 })
    return visible
  }, [pageNotes, palette, perf])

  useEffect(() => {
    if (!active) return
    setPage(visiblePage)
    const ids = new Set(filtered.map(note => noteKey(note.id)))
    setSelected(previous => {
      const next = previous.filter(id => ids.has(id))
      return next.length === previous.length ? previous : next
    })
  }, [active, filtered, visiblePage])

  function hasCustomFields() {
    const request = repository.getTabSession(tabId)?.lastQuery as { result?: { include_custom_fields?: boolean } } | null | undefined
    return Boolean(request?.result?.include_custom_fields)
  }

  const wasActive = useRef(active)
  useEffect(() => {
    const activated = active && !wasActive.current
    wasActive.current = active
    if (activated && customFields && !hasCustomFields()) void query(appliedProgram.current, true)
  }, [active, customFields, query])

  function changeViewProgram(program: NoteProgramChannel) {
    const normalized = normalizeNoteProgramChannel(program)
    setViewProgram(normalized)
    if (!includesAll(normalized)) setFrontExpanded(true)
    repository.updateTabViewState(tabId, { viewProgram: normalized })
    if (active && noteProgramChannelNeedsCustomFieldsLocally(normalized) && !hasCustomFields()) {
      void query(appliedProgram.current, true)
    }
  }

  function toggleSelection(ids: readonly string[], checked: boolean) {
    setSelected(previous => {
      const next = new Set(previous)
      for (const id of ids) {
        if (checked) next.add(id)
        else next.delete(id)
      }
      return [...next]
    })
  }

  async function create(format: 'html' | 'plate') {
    const signal = lifetime.current
    if (!active || !signal || signal.aborted) return
    const date = new Date()
    const pad = (part: number) => String(part).padStart(2, '0')
    const title = `${date.getFullYear()}${pad(date.getMonth() + 1)}${pad(date.getDate())}_${pad(date.getHours())}${pad(date.getMinutes())}`
    const note = await repository.createDocument({ title, format })
    if (!note || signal.aborted) return
    repository.addNoteToTab(tabId, note.id)
    selection.setNoteId(noteKey(note.id))
    notice({ kind: 'success', message: '创建成功' })
  }

  const fieldOptions = {
    categories: getOrderedNodeTypes().map(({ id, label }) => ({ value: id, label })),
    forms: getOrderedNoteForms().map(({ id, label }) => ({ value: id, label })),
  }
  const apply = async () => {
    if (await query(dataProgram, customFields, true)) setBackendExpanded(false)
  }
  const dataSummary = !dataProgram.rules.length
    ? dataProgram.default ? '当前默认加载全部节点。' : '当前默认不加载节点。'
    : JSON.stringify(dataProgram) === JSON.stringify(defaultData())
      ? '当前默认加载最近 1 个月到未来 1 个月的节点。'
      : `已配置 ${dataProgram.rules.length} 条规则；点击“编辑规则”可调整加载范围。`
  const frontSummary = includesAll(viewProgram) ? '默认显示当前已加载的全部节点。' : `已配置 ${viewProgram.rules.length} 条规则。`

  return <div className={styles.host}>
    <ListNotes rows={rows} total={filtered.length} page={visiblePage} pageSize={pageSize} loading={loading}
      currentNoteId={currentNoteId} selectedIds={selected} active={active} onPageChange={setPage} onPageSizeChange={setPageSize}
      onActivate={id => details.select(tabId, id, true)}
      onToggleSelection={(id, checked) => toggleSelection([id], checked)}
      onSelectPage={checked => toggleSelection(pageNotes.map(note => noteKey(note.id)), checked)}
      onClearSelection={() => setSelected([])} onBatchEdit={() => setBatch(true)} onCreate={create}
      onRefresh={() => void query(appliedProgram.current, customFields)} onRowsPainted={() => {
        if (!perf || rowsMarked.current || loading || !rows.length) return
        rowsMarked.current = true
        markBootPerf('notes-list.initialRows.painted', { count: rows.length })
      }} />
    {filterTarget && createPortal(<div hidden={!active}>
      <div className={styles.filterSection}>{backendExpanded
        ? <NoteProgramBar modelValue={dataProgram} fieldOptions={fieldOptions} onChange={setDataProgram} title="后端筛选"
          hintText="" applyText="执行" loading={loading} enableFullText
          helpText="决定从后端加载哪些节点，点击“执行”后生效并保存；规则按顺序执行，后面的添加/移除/筛选可以覆盖前面的结果。"
          onApply={() => void apply()} onReset={() => { setDataProgram(defaultData()); setBackendExpanded(false) }} />
        : <CollapsedFilter title="后端筛选" summary={dataSummary}>
          <button type="button" className={styles.button} onClick={() => setBackendExpanded(true)}>编辑规则</button>
          <button type="button" className={styles.button} disabled={loading} onClick={() => void apply()}>执行</button>
        </CollapsedFilter>}</div>
      <div className={`${styles.filterSection} ${styles.frontFilterSection}`}>{frontExpanded
        ? <NoteProgramBar modelValue={viewProgram} fieldOptions={fieldOptions} onChange={changeViewProgram} title="前端筛选"
          hintText="" applyText="即时生效" helpText="基于后端筛选的数据源实时筛选并渲染，修改后立即生效并保存。"
          onApply={() => setFrontExpanded(true)} onReset={() => {
            changeViewProgram(createIncludeAllProgram())
            setFrontExpanded(false)
          }} />
        : <CollapsedFilter title="前端筛选" summary={frontSummary}>
          <button type="button" className={styles.button} onClick={() => setFrontExpanded(true)}>编辑规则</button>
        </CollapsedFilter>}</div>
    </div>, filterTarget)}
    {batch && <BatchNoteEditDialog noteIds={selected} signal={workspaceSignal}
      submit={repository.batchUpdateNotes} onClose={() => setBatch(false)} onSaved={result => {
        setSelected([])
        notice(result.updated_count > 0
          ? { kind: 'success', message: `已更新 ${result.updated_count} 个节点` }
          : { kind: 'info', message: '没有需要更新的节点' })
      }} />}
  </div>
}

function CollapsedFilter({ title, summary, children }: { title: string; summary: string; children: React.ReactNode }) {
  return <div className={styles.collapsedFilter}>
    <div><div className={styles.filterTitle}>{title}</div><div className={styles.filterSummary}>{summary}</div></div>
    <div className={styles.filterActions}>{children}</div>
  </div>
}

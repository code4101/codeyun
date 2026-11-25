import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react'
import type { NoteNode } from '@/api/noteModel'
import { buildScanNoteProgramRequest, createIncludeAllProgram, type NoteRepository } from '@/api/noteRepository'
import { ensureNoteTypePaletteLoaded, getNodeTheme, getNodeTypeConfig, getNoteFormConfig } from '@/features/notes/nodeConfig'
import { getNoteTypePaletteState, subscribeNoteTypePalette } from '@/features/notes/noteTypePaletteState'
import { TimelineNotes, type TimelineAxisCount, type TimelineGroupBy, type TimelinePresentation } from './TimelineNotes'
import { createNoteSelection, type NoteDetailsState } from './noteDetailsState'

export interface DiaryTimelineProps {
  tabId: string
  details: NoteDetailsState
  signal?: AbortSignal
  repository: Pick<NoteRepository, 'queryNoteProgramForTab' | 'updateTabViewState' | 'getTabSession' | 'getTabNotes' | 'subscribeTabData'>
}

const emptyNotes: NoteNode[] = []

const presentation: TimelinePresentation = {
  color: note => getNodeTheme(note.node_type, note.color, note.note_types).baseColor,
  groupLabel: (group, key) => group === 'form' ? getNoteFormConfig(key).label : getNodeTypeConfig(key).label,
}

export default function DiaryTimelineView({
  tabId, details, signal: workspaceSignal, repository,
}: DiaryTimelineProps) {
  const [selection] = useState(createNoteSelection)
  const selected = useSyncExternalStore(selection.subscribe, selection.getNoteId)
  const [preferences, setPreferences] = useState<{ axisCount: TimelineAxisCount; groupBy: TimelineGroupBy }>(() => {
    const saved = repository.getTabSession(tabId)?.viewState
    return {
      axisCount: saved?.timelineAxisCount === 2 || saved?.timelineAxisCount === 3 ? saved.timelineAxisCount : 1,
      groupBy: saved?.timelineGroupBy === 'form' ? 'form' : 'category',
    }
  })
  const [loading, setLoading] = useState(false)
  const [failed, setFailed] = useState(false)
  const [ready, setReady] = useState(false)
  const [total, setTotal] = useState(0)
  const scope = useRef<{ signal: AbortSignal; pending: boolean } | null>(null)
  const notes = useSyncExternalStore(repository.subscribeTabData, () => {
    const notes = repository.getTabNotes(tabId)
    return notes.length ? notes : emptyNotes
  })
  const visibleNotes = useMemo(() => notes.filter(note => Number.isFinite(note.start_at)), [notes])
  useSyncExternalStore(subscribeNoteTypePalette, getNoteTypePaletteState)
  useLayoutEffect(() => details.register(tabId, { ...selection, remove: () => selection.setNoteId('') }), [details, selection, tabId])

  const reload = useCallback(async () => {
    const current = scope.current
    if (!current || current.signal.aborted || current.pending) return
    current.pending = true
    setLoading(true)
    setFailed(false)
    try {
      const result = await repository.queryNoteProgramForTab(tabId, buildScanNoteProgramRequest(createIncludeAllProgram(), {
        limit: 50000, order_by: 'start_at', order_desc: true, include_edges: false, include_custom_fields: false,
      }), { signal: current.signal })
      if (current.signal.aborted) return
      if (!result) { setFailed(true); return }
      setTotal(result.data.total_nodes)
      setReady(true)
    } catch {
      if (!current.signal.aborted) setFailed(true)
    } finally {
      current.pending = false
      if (!current.signal.aborted) setLoading(false)
    }
  }, [repository, tabId])

  useEffect(() => {
    const controller = new AbortController()
    const signal = workspaceSignal ? AbortSignal.any([controller.signal, workspaceSignal]) : controller.signal
    scope.current = { signal, pending: false }
    if (!signal.aborted) {
      void ensureNoteTypePaletteLoaded().catch(() => {})
      void reload()
    }
    return () => { controller.abort(); scope.current = null }
  }, [reload, workspaceSignal])

  return <TimelineNotes notes={visibleNotes} selected={selected} loading={loading} failed={failed} ready={ready}
    total={total} axisCount={preferences.axisCount} groupBy={preferences.groupBy} presentation={presentation}
    onPreferences={(axisCount, groupBy) => {
      setPreferences({ axisCount, groupBy })
      repository.updateTabViewState(tabId, { timelineAxisCount: axisCount, timelineGroupBy: groupBy })
    }}
    onSelect={id => { if (!workspaceSignal?.aborted) details.select(tabId, id, true) }} onReload={reload} />
}

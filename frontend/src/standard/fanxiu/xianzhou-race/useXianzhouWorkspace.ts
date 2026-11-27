import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { getFanxiuChars, updateFanxiuChar } from '@/api/fanxiu/characters'
import type { NoteNode } from '@/api/noteRepository'
import type { EditableNotePatch } from '@/features/notes/noteAutoSave'
import type { ReactRouteServices } from '@/router/reactRoute'
import { readPartnerSkills } from './partnerSkills'
import {
  buildPartnerRow, characterNotePayload, countsStorageKey, readPartnerCounts, sortedPartners,
  type PartnerName, type PartnerNotes, type PartnerRow,
} from './partners'

type Account = ReactRouteServices['account']

export function useXianzhouWorkspace(account: Account, generation: number, canCreate: boolean) {
  const [counts, setCounts] = useState(() => readPartnerCounts())
  const [order, setOrder] = useState(() => sortedPartners(counts))
  const [notes, setNotes] = useState<PartnerNotes>({})
  const [selection, setSelection] = useState<PartnerName | null>(null)
  const [loading, setLoading] = useState(true)
  const [refreshError, setRefreshError] = useState('')
  const [storageError, setStorageError] = useState('')
  const [pending, setPending] = useState<ReadonlySet<PartnerName>>(() => new Set())
  const [createErrors, setCreateErrors] = useState<Partial<Record<PartnerName, string>>>({})
  const countsRef = useRef(counts)
  const notesRef = useRef(notes)
  const refreshing = useRef(false)
  const catalogLoaded = useRef(false)
  const creating = useRef(new Set<PartnerName>())
  const lifetime = useRef<AbortController>(null)
  const noteRevision = useRef(0)
  const recentNotes = useRef(new Map<PartnerName, number>())
  const skills = useMemo(() => new Map(Object.entries(notes).map(([name, note]) => [name, readPartnerSkills(note.content)])), [notes])
  const rows = useMemo(() => order.map(partner => {
    const { name } = partner
    return buildPartnerRow(partner, counts[name], skills.get(name), notes[name])
  }), [counts, notes, order, skills])

  const active = (signal?: AbortSignal) => Boolean(signal && !signal.aborted && account.getGeneration() === generation)

  useLayoutEffect(() => {
    const controller = new AbortController()
    lifetime.current = controller
    const unsubscribe = account.subscribe(() => {
      if (account.getGeneration() !== generation) controller.abort()
    })
    return () => {
      unsubscribe()
      controller.abort()
      lifetime.current = null
      refreshing.current = false
      creating.current.clear()
    }
  }, [account, generation])

  function persistCounts(next: typeof counts) {
    try {
      localStorage.setItem(countsStorageKey, JSON.stringify(next))
      setStorageError('')
    } catch {
      setStorageError('无法保存本地数量，当前会话仍可继续编辑')
    }
  }

  function writeNote(name: PartnerName, note: NoteNode) {
    recentNotes.current.set(name, ++noteRevision.current)
    notesRef.current = { ...notesRef.current, [name]: note }
    setNotes(notesRef.current)
  }

  async function refresh() {
    const signal = lifetime.current?.signal
    if (!active(signal) || refreshing.current) return
    refreshing.current = true
    setLoading(true)
    setRefreshError('')
    const version = noteRevision.current
    try {
      const loaded = await getFanxiuChars(signal)
      if (!active(signal)) return
      const nextNotes: PartnerNotes = {}
      for (const { name } of order) {
        const fromServer = loaded.find(note => note.title === name)
        const savedDuringRead = (recentNotes.current.get(name) ?? 0) > version
        const latest = savedDuringRead && fromServer?.can_edit !== false ? notesRef.current[name] ?? fromServer : fromServer
        if (latest) nextNotes[name] = latest
      }
      notesRef.current = nextNotes
      setNotes(nextNotes)
      catalogLoaded.current = true
    } catch {
      if (active(signal)) setRefreshError('从云端获取数据失败，当前显示本地缓存数据')
    } finally {
      if (active(signal)) {
        const next = readPartnerCounts(countsRef.current)
        countsRef.current = next
        setCounts(next)
        setOrder(sortedPartners(next))
        setLoading(false)
        refreshing.current = false
      }
    }
  }

  useEffect(() => { void refresh() }, [account, generation])

  function canAdjust(name: PartnerName) {
    const note = notesRef.current[name]
    if (note) return note.can_edit !== false
    const available = Object.values(notesRef.current)
    return available.length ? available.some(note => note.can_edit !== false) : canCreate
  }

  function adjust(row: PartnerRow, delta: number) {
    if (!active(lifetime.current?.signal) || !canAdjust(row.name)) return
    const next = { ...countsRef.current, [row.name]: Math.max(0, countsRef.current[row.name] + delta) }
    countsRef.current = next
    setCounts(next)
    persistCounts(next)
  }

  async function select(row: PartnerRow) {
    const signal = lifetime.current?.signal
    if (!active(signal)) return
    const { name } = row
    setSelection(name)
    if (notesRef.current[name] || !canCreate || !catalogLoaded.current || refreshing.current || creating.current.has(name)) return
    creating.current.add(name)
    setPending(new Set(creating.current))
    setCreateErrors(previous => ({ ...previous, [name]: undefined }))
    try {
      // The server defaults new documents to an empty body and current start time.
      // An existing document may have been created in another tab since the list read.
      const note = await updateFanxiuChar(name, characterNotePayload(name, {}), signal)
      if (active(signal)) writeNote(name, note)
    } catch {
      if (active(signal)) setCreateErrors(previous => ({ ...previous, [name]: '初始化笔记失败，请重试' }))
    } finally {
      if (active(signal)) {
        creating.current.delete(name)
        setPending(new Set(creating.current))
      }
    }
  }

  function canSave(name: PartnerName) {
    const note = notesRef.current[name]
    // Keepalive is allowed on normal navigation, even after aborting ordinary requests.
    return account.getGeneration() === generation && Boolean(account.getSnapshot().token && note && note.can_edit !== false)
  }

  async function save(name: PartnerName, note: NoteNode, patch: EditableNotePatch = {}) {
    const signal = lifetime.current?.signal
    if (!signal || !canSave(name)) throw new Error('当前文档不可编辑')
    const payload = characterNotePayload(name, Object.keys(patch).length ? patch : note)
    let updated: NoteNode | null
    if (note.id) {
      const { updateCharacterNote } = await import('./noteTransport')
      signal.throwIfAborted()
      updated = await updateCharacterNote(note.id, payload, signal)
    } else {
      updated = await updateFanxiuChar(name, payload, signal)
    }
    signal.throwIfAborted()
    if (!updated || !active(signal)) throw new Error('保存失败')
    writeNote(name, updated)
    return updated
  }

  function onNoteChange(name: PartnerName, note: NoteNode) {
    if (active(lifetime.current?.signal) && canSave(name)) writeNote(name, note)
  }

  return {
    rows, selection, selectedNote: selection ? notes[selection] : undefined,
    selectedPending: selection ? pending.has(selection) || (loading && !notes[selection]) : false,
    selectedError: selection ? createErrors[selection] : undefined,
    loading, refreshError, storageError, refresh, select, adjust, canAdjust, canSave, save, onNoteChange,
  }
}

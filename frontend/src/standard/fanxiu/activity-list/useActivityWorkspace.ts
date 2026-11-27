import { useEffect, useRef, useState } from 'react'
import {
  getFanxiuActivityList, getFanxiuActivityNote, saveFanxiuActivityList, saveFanxiuActivityNote,
  type FanxiuActivityItem, type FanxiuActivityListSnapshot,
} from '@/api/fanxiu/activities'
import type { NoteNode } from '@/api/noteRepository'
import type { EditableNotePatch } from '@/features/notes/noteAutoSave'
import { createAutoSave } from '@/utils/autoSave'
import {
  activityDate, activityDatePatch, activityRequestError, activityStartTimestamp, normalizeActivitySnapshot, sortActivityRows,
} from './activityList'

interface Selection {
  id: string
  note: NoteNode | null
  loading: boolean
  error?: string
}

const emptySnapshot: FanxiuActivityListSnapshot = { items: [] }

function syncNoteWithRow(note: NoteNode, row: FanxiuActivityItem): NoteNode {
  return { ...note, title: row.name, start_at: activityStartTimestamp(row.start_date) }
}

export function useActivityWorkspace(draftKey: string | null, isCurrentAccount: () => boolean) {
  const canEdit = Boolean(draftKey)
  const [today, setToday] = useState(activityDate)
  const [snapshot, setSnapshot] = useState(emptySnapshot)
  const [selection, setSelection] = useState<Selection | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState('')
  const [saveError, setSaveError] = useState('')

  const alive = useRef(false)
  const snapshotRef = useRef(snapshot)
  const selectedId = useRef('')
  const notes = useRef(new Map<string, NoteNode>())
  const pendingNotes = useRef(new Map<string, Promise<void>>())
  const writes = useRef(Promise.resolve())

  // The note PUT also writes the list snapshot on the server. Queue both PUTs
  // so a draft with an older note reference cannot overwrite a newly created note.
  function write<T>(operation: () => Promise<T>): Promise<T> {
    const result = writes.current.then(() => {
      if (!isCurrentAccount()) throw new Error('当前账号已切换')
      return operation()
    })
    writes.current = result.then(() => undefined, () => undefined)
    return result
  }

  const [autosave] = useState(() => createAutoSave<FanxiuActivityListSnapshot>({
    debounceMs: 800,
    storageKey: () => draftKey,
    equals: (left, right) => JSON.stringify(left) === JSON.stringify(right),
    save: value => write(async () => {
      const items = value.items.map(row => {
        const noteId = notes.current.get(row.id)?.id
        return noteId ? { ...row, note_id: String(noteId) } : row
      })
      const saved = await saveFanxiuActivityList({ items })
      if (alive.current) setSaveError('')
      return normalizeActivitySnapshot(saved, activityDate())
    }),
    onError: reason => {
      if (alive.current) setSaveError(activityRequestError(reason, '自动保存活动列表失败'))
    },
  }))

  function replaceSnapshot(value: FanxiuActivityListSnapshot) {
    snapshotRef.current = value
    setSnapshot(value)
  }

  function updateRows(items: FanxiuActivityItem[]) {
    const next = { items }
    replaceSnapshot(next)
    if (canEdit) autosave.markDirty(normalizeActivitySnapshot(next, activityDate()))
  }

  function findRow(id: string) {
    return snapshotRef.current.items.find(row => row.id === id)
  }

  function updateRow(id: string, patch: Partial<FanxiuActivityItem>, sort = false) {
    const row = findRow(id)
    if (!row || Object.entries(patch).every(([field, value]) => row[field as keyof typeof row] === value)) return
    const items = snapshotRef.current.items.map(item => item.id === id ? { ...item, ...patch } : item)
    updateRows(sort ? sortActivityRows(items, activityDate()) : items)

    const previousNote = notes.current.get(id)
    if (previousNote && ('name' in patch || 'start_date' in patch)) {
      rememberNote(id, previousNote, true)
    }
  }

  useEffect(() => {
    alive.current = true
    let active = true
    if (canEdit) autosave.start()
    void getFanxiuActivityList().then(response => {
      if (!active || !isCurrentAccount()) return
      const current = activityDate()
      const remote = normalizeActivitySnapshot(response, current)
      if (!canEdit) {
        replaceSnapshot(remote)
        return
      }
      const draft = autosave.loadSnapshot(remote, { draftStrategy: 'auto' })
      const restored = normalizeActivitySnapshot(draft.snapshot ?? remote, current)
      replaceSnapshot(restored)
      if (draft.restored) autosave.markDirty(restored)
    }).catch(reason => {
      if (active && isCurrentAccount()) setLoadError(activityRequestError(reason, '读取活动列表失败'))
    }).finally(() => {
      if (active && isCurrentAccount()) setLoading(false)
    })
    const ticker = window.setInterval(() => setToday(activityDate()), 60_000)
    return () => {
      alive.current = false
      active = false
      if (canEdit) autosave.dispose({ flush: isCurrentAccount() })
      window.clearInterval(ticker)
    }
  }, [autosave, canEdit, isCurrentAccount])

  useEffect(() => {
    const current = snapshotRef.current.items
    const items = sortActivityRows(current, today)
    if (items.some((row, index) => row !== current[index])) replaceSnapshot({ items })
  }, [today])

  function rememberNote(id: string, note: NoteNode, publish: boolean) {
    const row = findRow(id)
    if (!row || !isCurrentAccount()) return
    const synced = syncNoteWithRow(note, row)
    notes.current.set(id, synced)
    if (canEdit && note.id && row.note_id !== String(note.id)) updateRow(id, { note_id: String(note.id) })
    if (publish && alive.current && selectedId.current === id) {
      setSelection({ id, note: synced, loading: false })
    }
  }

  function clearSelection() {
    selectedId.current = ''
    setSelection(null)
  }

  function canSaveNote(id: string) {
    return canEdit && isCurrentAccount() && Boolean(findRow(id))
  }

  async function loadNote(id: string) {
    try {
      if (canEdit && !await autosave.flush()) throw new Error('活动列表尚未保存，请稍后重试')
      if (!alive.current || !isCurrentAccount() || !findRow(id)) return
      let note = await getFanxiuActivityNote(id)
      if (!alive.current || !isCurrentAccount()) return
      if (!note && canEdit && selectedId.current === id) {
        note = await write(async () => {
          const row = findRow(id)
          if (!row?.name.trim() || !alive.current || selectedId.current !== id) return null
          const created = await saveFanxiuActivityNote(id, { title: row.name, content: '', start_at: activityStartTimestamp(row.start_date) })
          rememberNote(id, created, true)
          return created
        })
        if (note) return
      }
      if (note) rememberNote(id, note, true)
      else if (selectedId.current === id && alive.current) setSelection({ id, note: null, loading: false })
    } catch (reason) {
      if (alive.current && selectedId.current === id && isCurrentAccount()) {
        setSelection({ id, note: null, loading: false, error: activityRequestError(reason, '加载活动文档失败') })
      }
    }
  }

  function selectRow(row: FanxiuActivityItem) {
    if (!row.name.trim()) {
      clearSelection()
      return
    }
    selectedId.current = row.id
    const cached = notes.current.get(row.id)
    if (cached) {
      setSelection({ id: row.id, note: cached, loading: false })
      return
    }
    setSelection({ id: row.id, note: null, loading: true })
    if (pendingNotes.current.has(row.id)) return
    const request = loadNote(row.id).finally(() => pendingNotes.current.delete(row.id))
    pendingNotes.current.set(row.id, request)
  }

  function addRow(row: FanxiuActivityItem) {
    clearSelection()
    updateRows([row, ...snapshotRef.current.items])
  }

  function removeRow(id: string) {
    if (selectedId.current === id) clearSelection()
    notes.current.delete(id)
    updateRows(snapshotRef.current.items.filter(row => row.id !== id))
  }

  async function saveNote(id: string, note: NoteNode, patch: EditableNotePatch = {}) {
    const row = findRow(id)
    if (!row || !canSaveNote(id)) throw new Error('当前活动无法保存')
    if (typeof patch.start_at === 'number' && Number.isFinite(patch.start_at) && patch.start_at > 0) {
      const date = activityDate(new Date(patch.start_at))
      if (date !== row.start_date) {
        updateRow(id, activityDatePatch(row, 'start_date', date), true)
        if (!await autosave.flush()) throw new Error('活动日期尚未保存，请稍后重试')
      }
    }
    return write(async () => {
      if (!canSaveNote(id)) throw new Error('当前活动无法保存')
      const updated = await saveFanxiuActivityNote(id, Object.keys(patch).length ? patch : note)
      rememberNote(id, updated, false)
      // The API echoes the date stored when the PUT began. Keep any newer
      // table edit that arrived while saving the note body.
      const latestRow = findRow(id)
      return latestRow ? syncNoteWithRow(updated, latestRow) : updated
    })
  }

  function onNoteChange(id: string, note: NoteNode) {
    const row = findRow(id)
    if (!row || !canSaveNote(id)) return
    if (Number.isFinite(note.start_at) && note.start_at > 0) {
      updateRow(id, { start_date: activityDate(new Date(note.start_at)) }, true)
    }
    rememberNote(id, note, true)
  }

  return { today, rows: snapshot.items, loading, loadError, saveError, selection,
    selectRow, addRow, removeRow, updateRow, canSaveNote, saveNote, onNoteChange }
}

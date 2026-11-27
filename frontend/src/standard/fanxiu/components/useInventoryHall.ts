import { useEffect, useRef, useState } from 'react'
import { errorMessage } from '@/api/httpErrors'
import type { FanxiuInventoryItem } from '@/api/fanxiu/inventory'
import type { NoteNode } from '@/api/noteRepository'
import type { EditableNotePatch } from '@/features/notes/noteAutoSave'
import { createAutoSave } from '@/utils/autoSave'
import {
  inventoryDate, inventoryNoteFields, normalizeInventoryItem, normalizeInventorySnapshot, sortInventoryRows, syncInventoryNote,
  type InventorySection, type InventorySnapshot,
} from './inventoryHall'

export interface InventoryHallSource<Key extends string> {
  sections: readonly InventorySection<Key>[]
  idPrefix: string
  loadSnapshot: () => Promise<InventorySnapshot<Key>>
  saveSnapshot: (snapshot: InventorySnapshot<Key>) => Promise<InventorySnapshot<Key>>
  getNote: (id: string) => Promise<NoteNode | null>
  saveNote: (id: string, data: Partial<NoteNode>) => Promise<NoteNode>
}

interface Selection {
  id: string
  note?: NoteNode
  loading?: boolean
  error?: string
}

export function useInventoryHall<Key extends string>(
  source: InventoryHallSource<Key>, draftKey: string | null, isCurrentAccount: () => boolean,
) {
  const canEdit = Boolean(draftKey)
  const normalizeSnapshot = (snapshot: InventorySnapshot<Key> | null) =>
    normalizeInventorySnapshot(snapshot, source.sections, source.idPrefix)
  const [snapshot, setSnapshot] = useState(() => normalizeSnapshot(null))
  const [selection, setSelection] = useState<Selection | null>(null)
  const [load, setLoad] = useState({ loading: true, error: '' })
  const [saveError, setSaveError] = useState('')

  const latest = useRef(snapshot)
  const isMounted = useRef(false)
  const hydrated = useRef(false)
  const selectedId = useRef('')
  const notes = useRef(new Map<string, NoteNode>())
  const pendingNotes = useRef(new Map<string, Promise<void>>())
  const writes = useRef(Promise.resolve())

  function write<T>(operation: () => Promise<T>): Promise<T> {
    // Both inventory and note PUTs persist a snapshot on the server.
    const result = writes.current.then(() => {
      if (!isCurrentAccount()) throw new Error('当前账号已切换')
      return operation()
    })
    writes.current = result.then(() => undefined, () => undefined)
    return result
  }

  const [autosave] = useState(() => createAutoSave<InventorySnapshot<Key>>({
    storageKey: () => draftKey,
    debounceMs: 800,
    equals: (left, right) => JSON.stringify(left) === JSON.stringify(right),
    save: value => write(async () => {
      // Reapply note references created while this snapshot was queued.
      for (const { key } of source.sections) {
        value[key] = value[key].map(row => {
          const note = notes.current.get(row.id)
          return note?.id ? { ...row, note_id: String(note.id) } : row
        })
      }
      const saved = await source.saveSnapshot(normalizeSnapshot(value))
      if (isMounted.current && isCurrentAccount()) setSaveError('')
      return normalizeSnapshot(saved)
    }),
    onError: error => {
      if (isMounted.current && isCurrentAccount()) setSaveError(errorMessage(error))
    },
  }))

  function replaceSnapshot(value: InventorySnapshot<Key>) {
    latest.current = value
    setSnapshot(value)
  }

  useEffect(() => {
    isMounted.current = true
    let active = true
    if (canEdit) autosave.start()
    void source.loadSnapshot().then(response => {
      if (!active || !isCurrentAccount()) return
      const remote = normalizeSnapshot(response)
      const draft = canEdit ? autosave.loadSnapshot(remote, { draftStrategy: 'auto' }) : null
      const restored = draft?.restored ? normalizeSnapshot(draft.snapshot ?? remote) : remote
      replaceSnapshot(restored)
      hydrated.current = true
      if (draft?.restored) autosave.markDirty(restored)
      setLoad({ loading: false, error: '' })
    }).catch(error => {
      if (active && isCurrentAccount()) setLoad({ loading: false, error: errorMessage(error) })
    })
    return () => {
      active = false
      isMounted.current = false
      if (canEdit) autosave.dispose({ flush: isCurrentAccount() })
    }
  }, [autosave, canEdit, isCurrentAccount, source])

  function findRow(id: string) {
    for (const { key } of source.sections) {
      const row = latest.current[key].find(item => item.id === id)
      if (row) return { key, row }
    }
    return null
  }

  function updateRows(key: Key, rows: FanxiuInventoryItem[], persist = true) {
    const next = { ...latest.current, [key]: rows }
    replaceSnapshot(next)
    if (persist && canEdit && hydrated.current && isCurrentAccount()) autosave.markDirty(next)
  }

  function selectNote(id: string, note: NoteNode) {
    if (isMounted.current && selectedId.current === id) setSelection({ id, note })
  }

  function updateRow(key: Key, id: string, patch: Partial<FanxiuInventoryItem>, persist = true) {
    const old = latest.current[key].find(item => item.id === id)
    if (!old || Object.entries(patch).every(([field, value]) => old[field as keyof FanxiuInventoryItem] === value)) return
    const row = { ...old, ...patch }
    const rows = latest.current[key].map(item => item.id === id ? row : item)
    updateRows(key, patch.date === undefined ? rows : sortInventoryRows(rows), persist)
    const note = notes.current.get(id)
    if (note && (patch.name !== undefined || patch.rank !== undefined || patch.date !== undefined)) {
      const synced = syncInventoryNote(note, row)
      notes.current.set(id, synced)
      selectNote(id, synced)
    }
  }

  function clearSelection() {
    selectedId.current = ''
    setSelection(null)
  }

  function addRow(key: Key) {
    const row = normalizeInventoryItem(null, source.idPrefix)
    clearSelection()
    updateRows(key, sortInventoryRows([row, ...latest.current[key]]))
    return row.id
  }

  function removeRow(key: Key, id: string) {
    if (selectedId.current === id) clearSelection()
    notes.current.delete(id)
    updateRows(key, latest.current[key].filter(row => row.id !== id))
  }

  function rememberNote(id: string, note: NoteNode) {
    const entry = findRow(id)
    if (!entry || !isCurrentAccount()) return
    const synced = syncInventoryNote(note, entry.row)
    notes.current.set(id, synced)
    if (note.id && entry.row.note_id !== String(note.id)) updateRow(entry.key, id, { note_id: String(note.id) }, false)
    selectNote(id, synced)
  }

  function canSaveNote(id: string) {
    return canEdit && isCurrentAccount() && Boolean(findRow(id))
  }

  async function loadNote(id: string) {
    try {
      if (canEdit && !await autosave.flush()) throw new Error('仓库尚未保存，请稍后重试')
      if (!isMounted.current || !isCurrentAccount() || !findRow(id)) return
      const note = await source.getNote(id)
      if (note) {
        rememberNote(id, note)
        return
      }
      if (!isMounted.current || !isCurrentAccount() || selectedId.current !== id) return
      if (canEdit) {
        const created = await write(async () => {
          const row = findRow(id)?.row
          if (!row?.name.trim() || !isMounted.current || selectedId.current !== id) return
          const saved = await source.saveNote(id, { ...inventoryNoteFields(row), content: '' })
          rememberNote(id, saved)
          return saved
        })
        if (created) return
      }
      if (isMounted.current && selectedId.current === id && isCurrentAccount()) setSelection({ id })
    } catch (error) {
      if (isMounted.current && selectedId.current === id && isCurrentAccount()) setSelection({ id, error: errorMessage(error) })
    }
  }

  function selectRow(row: FanxiuInventoryItem) {
    if (!row.name.trim()) {
      clearSelection()
      return
    }
    selectedId.current = row.id
    const note = notes.current.get(row.id)
    if (note) {
      setSelection({ id: row.id, note })
      return
    }
    setSelection({ id: row.id, loading: true })
    if (pendingNotes.current.has(row.id)) return
    const request = loadNote(row.id).finally(() => pendingNotes.current.delete(row.id))
    pendingNotes.current.set(row.id, request)
  }

  function updateNoteMetadata(id: string, note: EditableNotePatch) {
    const entry = findRow(id)
    if (!entry) return
    const patch: Partial<FanxiuInventoryItem> = {}
    if (typeof note.weight === 'number' && Number.isFinite(note.weight)) patch.rank = Math.round(note.weight)
    if (typeof note.start_at === 'number' && Number.isFinite(note.start_at) && note.start_at > 0) {
      patch.date = inventoryDate(new Date(note.start_at))
    }
    updateRow(entry.key, id, patch)
  }

  function onNoteChange(id: string, note: NoteNode) {
    if (!canSaveNote(id)) return
    updateNoteMetadata(id, note)
    rememberNote(id, note)
  }

  async function saveNote(id: string, note: NoteNode, patch: EditableNotePatch = {}) {
    if (!canSaveNote(id)) throw new Error('当前条目无法保存')
    const payload = Object.keys(patch).length ? patch : note
    updateNoteMetadata(id, payload)
    if (!await autosave.flush()) throw new Error('仓库尚未保存，请稍后重试')
    return write(async () => {
      if (!findRow(id)) throw new Error('当前条目已删除')
      const saved = await source.saveNote(id, payload)
      rememberNote(id, saved)
      return saved
    })
  }

  return { snapshot, selection, load, saveError, updateRow, addRow, removeRow, selectRow, canSaveNote, saveNote, onNoteChange }
}

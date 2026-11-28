import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type DragEvent as ReactDragEvent } from 'react'
import type { LingnetApi, OutboxAttachment, OutboxItem } from '@lingnet/apiClient'
import { queueEdits } from '@lingnet/chat/queueEdits'
import type { SessionQueueProps } from '@lingnet/chat/sessionQueueProps'
import { queuedAt } from '@lingnet/chat/time'

export type SessionQueueActions = Pick<LingnetApi, 'cacheScope' | 'editOutbox' | 'editOutboxControl'
  | 'removeOutbox' | 'resendOutbox' | 'reorderOutbox' | 'pauseOutbox'>

const pendingStates = new Set(['pending', 'failed', 'uncertain'])
const canMove = (item: OutboxItem) => pendingStates.has(item.state)

export function useSessionQueue(props: SessionQueueProps & {
  api: SessionQueueActions; signal: AbortSignal
  replace(items: OutboxItem[]): void; changed(result?: unknown): void
  errorMessage(error: unknown): string
}) {
  const { api, signal, items, readonly, active, errorMessage } = props
  const edits = useMemo(() => queueEdits(api, api.cacheScope || '/api'), [api])
  const current = useRef(props)
  const mounted = useRef(false)
  const removed = useRef(new Set<string>())
  const openingEdit = useRef(false)
  const openingModel = useRef(false)
  const busyFiles = useRef(false)
  const filesBusy = useCallback((busy: boolean) => { busyFiles.current = busy }, [])
  const dragged = useRef('')
  const [over, setOver] = useState('')
  const [dragging, setDragging] = useState('')
  const [editing, setEditing] = useState('')
  const [draft, setDraft] = useState('')
  const [files, setFiles] = useState<OutboxAttachment[]>([])
  const [modelEditor, setModelEditor] = useState<OutboxItem>()
  const [retryItem, setRetryItem] = useState<OutboxItem>()
  const [notice, setNotice] = useState('')
  const [, setEditRevision] = useState(0)
  const [clock, setClock] = useState(Date.now)
  const writable = !readonly && active !== false && !signal.aborted
  const ai = props.ai || items[0]?.ai || ''
  const session = props.session || items[0]?.session_id || ''
  const rows = edits.overlay(items, ai, session).filter(item => !removed.current.has(item.id))

  const live = () => mounted.current && !signal.aborted
  const permitted = () => live() && !current.current.readonly && current.current.active !== false
  const movable = (item: OutboxItem) => writable && canMove(item)
  const changed = (result?: unknown) => { if (live()) current.current.changed(result) }

  useLayoutEffect(() => { current.current = props })
  useLayoutEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])
  useEffect(() => {
    const unsubscribe = edits.subscribe(() => {
      if (!live()) return
      setEditRevision(revision => revision + 1)
      current.current.changed()
    })
    return () => { unsubscribe() }
  }, [edits, signal])
  useEffect(() => { edits.reconcile(items, ai, session) }, [edits, items, ai, session])
  useEffect(() => {
    if (!writable) {
      endDrag()
      setRetryItem(undefined)
      if (readonly) {
        setEditing('')
        setModelEditor(undefined)
      }
      return
    }
    const sync = () => { if (permitted() && navigator.onLine !== false) void edits.flush() }
    sync()
    const timer = window.setInterval(sync, 4000)
    window.addEventListener('online', sync)
    return () => { clearInterval(timer); window.removeEventListener('online', sync) }
  }, [edits, writable, readonly, signal])
  const recovering = !!props.failedTurn && !!props.autoRecovery?.pending && !props.manualPaused
  useEffect(() => {
    if (!recovering || active === false) return
    const tick = () => setClock(Date.now())
    tick()
    const timer = window.setInterval(tick, 1000)
    return () => clearInterval(timer)
  }, [recovering, active])

  async function action(send: () => Promise<unknown>) {
    if (!permitted()) return false
    setNotice('')
    try { changed(await send()); return live() }
    catch (error) { if (live()) setNotice(errorMessage(error)); changed(); return false }
  }
  async function edit(item: OutboxItem) {
    if (!permitted() || item.kind !== 'message' || !canMove(item) || busyFiles.current || editing || openingEdit.current) return
    openingEdit.current = true
    try {
      await edits.flush()
      if (!permitted()) return
      if (edits.get(item) && !edits.get(item)?.acknowledged) throw new Error('上次修改尚未同步，请联网后重试')
      const { item: saved } = await api.editOutbox(item.ai, item.session_id, item.id, { editing: true })
      if (saved?.editing !== true) throw new Error('服务尚不支持编辑保护，请刷新后重试')
      if (permitted()) {
        setEditing(item.id)
        setDraft(saved.text)
        setFiles(saved.attachments.map(file => ({ ...file })))
        setNotice('')
      }
      changed()
    } catch (error) { if (live()) setNotice(errorMessage(error)); changed() }
    finally { openingEdit.current = false }
  }
  async function save(item: OutboxItem) {
    if (!permitted() || item.kind !== 'message') return false
    if (editing !== item.id) { await edits.flush(); return permitted() && (!edits.get(item) || !!edits.get(item)?.acknowledged) }
    if (busyFiles.current) { setNotice('请等待附件上传完成，或移除上传失败的附件'); return false }
    const text = draft.trim()
    if (!text && !files.length) { setNotice('消息不能为空'); return false }
    // 将释放后端编辑保护的意图一起落盘，断网后仍可重试同一条。
    try { edits.save(item, text, files, true) }
    catch (error) { setNotice(`本地保存失败，编辑已保留：${errorMessage(error)}`); return false }
    setNotice('')
    setEditing('')
    await edits.flush()
    return permitted() && (!edits.get(item) || !!edits.get(item)?.acknowledged)
  }
  async function cancelEdit(item: OutboxItem) {
    if (!busyFiles.current && await action(() => api.editOutbox(item.ai, item.session_id, item.id, { editing: false }))) setEditing('')
  }
  async function remove(item: OutboxItem) {
    if (!permitted() || !canMove(item) || removed.current.has(item.id)) return
    const index = current.current.items.findIndex(row => row.id === item.id)
    // 在途的旧轮询不会把已确认删除的行重新显示。
    removed.current.add(item.id)
    current.current.replace(current.current.items.filter(row => row.id !== item.id))
    if (editing === item.id) setEditing('')
    setNotice('')
    try { await api.removeOutbox(item.ai, item.session_id, item.id); edits.discard(item) }
    catch (error) {
      if ((error as { response?: { status?: number } }).response?.status === 404 && edits.get(item)) {
        edits.discard(item)
      } else {
        removed.current.delete(item.id)
        if (!live()) return
        const restored = current.current.items.slice()
        if (!restored.some(row => row.id === item.id)) restored.splice(Math.max(0, index), 0, item)
        current.current.replace(restored)
        setNotice(errorMessage(error))
      }
    }
    changed()
  }
  async function guide(item: OutboxItem) {
    if (await save(item)) await action(() => api.editOutbox(item.ai, item.session_id, item.id, { steer: true }))
  }
  async function retry(item: OutboxItem, confirmed = false) {
    if (!permitted()) return
    if (item.state === 'uncertain' && !confirmed) { setRetryItem(item); return }
    setRetryItem(undefined)
    if (await save(item)) await action(() => api.resendOutbox(item.ai, item.session_id, item.id))
  }
  async function editModel(item: OutboxItem) {
    if (!permitted() || !canMove(item) || modelEditor || openingModel.current) return
    openingModel.current = true
    try {
      const result = await api.editOutboxControl(item.ai, item.session_id, item.id, undefined, true)
      const saved = result.item
      if (saved?.editing !== true) throw new Error('服务尚不支持控制项编辑保护，请刷新后重试')
      if (permitted()) { setModelEditor(saved); setNotice('') }
      changed(result)
    } catch (error) { if (live()) setNotice(errorMessage(error)); changed() }
    finally { openingModel.current = false }
  }
  function keydown(event: KeyboardEvent, item: OutboxItem) {
    if (event.isComposing || event.keyCode === 229) return
    if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); void save(item) }
    else if (event.key === 'Escape') { event.preventDefault(); void cancelEdit(item) }
  }

  function startDrag(event: DragEvent, item: OutboxItem) {
    if (!permitted() || !canMove(item)) { event.preventDefault(); return }
    dragged.current = item.id
    setDragging(item.id)
    if (event.dataTransfer) {
      event.dataTransfer.effectAllowed = 'move'
      event.dataTransfer.setData('text/plain', item.text || item.kind)
    }
  }
  function enterDrag(event: ReactDragEvent, item: OutboxItem) {
    if (!dragged.current || !permitted()) return
    event.preventDefault()
    event.stopPropagation()
    if (event.dataTransfer) event.dataTransfer.dropEffect = canMove(item) ? 'move' : 'none'
    setOver(canMove(item) && item.id !== dragged.current ? item.id : '')
  }
  function endDrag() {
    dragged.current = ''
    setDragging('')
    setOver('')
  }
  const indexOf = (id: string) => rows.findIndex(row => row.id === id)
  function drop(event: ReactDragEvent, target: OutboxItem) {
    const from = dragged.current
    if (!from || !permitted()) return
    event.preventDefault()
    event.stopPropagation()
    endDrag()
    const start = indexOf(from), end = indexOf(target.id)
    if (start < 0 || end < 0 || start === end || !canMove(target)) return
    const ordered = rows.slice()
    const [moved] = ordered.splice(start, 1)
    ordered.splice(end, 0, moved)
    current.current.replace(ordered)
    void action(() => api.reorderOutbox(moved.ai, moved.session_id, ordered.filter(canMove).map(item => item.id)))
  }

  function status(item: OutboxItem) {
    const pending = edits.get(item)
    if (pending && !pending.acknowledged) return pending.blocked ? '修改待核对' : '修改待同步'
    if (item.editing || editing === item.id) return '编辑中，等待保存'
    if (item.state !== 'pending') return { sending: '正在发送…', sent: '已发出', failed: '未能发送', uncertain: '不确定发没发出' }[item.state]
    return item.steer ? '正在引导…' : queuedAt(item)
  }
  const seconds = Math.max(0, Math.ceil((props.autoRecovery?.retry_at ?? 0) - clock / 1000))
  return {
    rows, edits, notice, changed, action, writable, permitted, movable, status,
    editing, draft, files, setDraft, setFiles, edit, save, keydown, remove, guide, retry, retryItem,
    closeRetry: () => setRetryItem(undefined), filesBusy,
    modelEditor, editModel, closeModel: () => setModelEditor(undefined),
    dragging, startDrag, enterDrag, endDrag, drop,
    dropSide: (item: OutboxItem) => dragging && over === item.id ? indexOf(dragging) > indexOf(item.id) ? 'before' : 'after' : '',
    recoveryText: !props.failedTurn || props.manualPaused ? '队列已暂停'
      : !recovering ? '上一条任务未完成，等待核对'
        : seconds ? `上一条中断，${seconds} 秒后自动恢复` : '上一条中断，正在自动恢复…',
    recoveryAction: props.manualPaused || !props.failedTurn ? '继续' : recovering ? undefined : '重试上一条',
  }
}

import React, { useLayoutEffect, useRef, useState, type CSSProperties } from 'react'
import { removeVirtualNoteCategory } from '@/api/noteTypes'
import { StandardColorPicker } from '@/features/color-tools/components/StandardColorPicker'
import { fromHex, getReadableTextColor, resolveMappedStandardColorInfo } from '@/features/color-tools/colorToolkit'
import { useControlledSortable } from '@/utils/useControlledSortable'
import {
  ensureNoteTypePaletteLoaded, getDefaultNodeTypeConfig, getEditableNoteTypePaletteItems,
  NOTE_CATEGORY_UNCATEGORIZED, normalizeNodeColor, saveNoteTypePalette, type NoteTypePaletteItem,
} from '../nodeConfig'
import { isVirtualNoteCategory } from '../noteSemantics'
import { NoteDialog } from './NoteDialog'

const isUncategorized = (item: NoteTypePaletteItem) => item.key === NOTE_CATEGORY_UNCATEGORIZED
const hasUsage = (item: NoteTypePaletteItem) => Number(item.usageCount ?? 0) > 0
const colorOf = (item: NoteTypePaletteItem) => normalizeNodeColor(item.color) ?? getDefaultNodeTypeConfig(item.key).baseColor

function ordered(items: NoteTypePaletteItem[]) {
  return [...items].sort((a, b) => a.order - b.order || a.label.localeCompare(b.label, 'zh-Hans-CN'))
}

export function NoteTypeManagerDialog({ onClose, onSaved }: { onClose: () => void; onSaved: (message: string) => void }) {
  const [draft, setDraft] = useState<NoteTypePaletteItem[]>([])
  const [loading, setLoading] = useState(true)
  const [loaded, setLoaded] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [removing, setRemoving] = useState<NoteTypePaletteItem>()
  const list = useRef<HTMLDivElement>(null)
  const mounted = useRef(false)
  const writing = useRef(false)
  const items = ordered(draft)

  async function load() {
    setLoading(true)
    setError('')
    try {
      await ensureNoteTypePaletteLoaded(true)
      if (!mounted.current) return
      const data = getEditableNoteTypePaletteItems()
      setDraft(data.map(item => ({ ...item })))
      setLoaded(true)
    } catch {
      if (mounted.current) setError('加载分类配置失败')
    } finally {
      if (mounted.current) setLoading(false)
    }
  }

  useLayoutEffect(() => {
    mounted.current = true
    void load()
    return () => { mounted.current = false }
  }, [])

  function patchItem(key: string, patch: Partial<NoteTypePaletteItem>) {
    if (writing.current) return
    setDraft(current => current.map(item => item.key === key ? { ...item, ...patch } : item))
  }

  function move(from: number, to: number) {
    if (writing.current) return
    setDraft(current => {
      const next = ordered(current)
      const item = next[from]
      if (!item || to < 0 || to >= next.length) return current
      next.splice(from, 1)
      next.splice(to, 0, item)
      return next.map((entry, index) => ({ ...entry, order: index * 10 }))
    })
  }

  useControlledSortable(list, loaded && !busy && items.length > 1, '.note-category-manager-row', move, 'note-category-sort-ghost')

  async function write(operation: () => Promise<unknown>, success: string, failure: string) {
    if (!mounted.current || writing.current || !loaded) return
    writing.current = true
    setBusy(true)
    setError('')
    try {
      await operation()
      if (mounted.current) onSaved(success)
    } catch {
      if (mounted.current) setError(failure)
    } finally {
      writing.current = false
      if (mounted.current) setBusy(false)
    }
  }

  function save() {
    const normalized = draft.map((item, index) => ({
      ...item, label: item.label.trim() || item.key, description: (item.description || '').trim(),
      color: isUncategorized(item) ? null : colorOf(item), order: Number.isFinite(item.order) ? item.order : index * 10,
    }))
    const labels = new Set<string>()
    for (const item of normalized) {
      const key = item.label.toLocaleLowerCase('zh-Hans-CN')
      if (!item.key.startsWith('anchor:') && (!key || labels.has(key))) {
        setError(key ? `分类名称不能重复：${item.label}` : '分类名称不能为空')
        return
      }
      if (!item.key.startsWith('anchor:')) labels.add(key)
    }
    void write(() => saveNoteTypePalette(normalized), '分类配置已保存', '保存分类配置失败')
  }

  function confirmRemoval() {
    if (!removing || writing.current) return
    const key = removing.key
    setRemoving(undefined)
    void write(async () => {
      await removeVirtualNoteCategory(key)
      await ensureNoteTypePaletteLoaded(true).catch(error => console.warn('旧分类已移除，刷新配置失败', error))
    }, '旧分类已移除', '移除旧分类失败')
  }

  const disabled = !loaded || loading || busy
  return <>
    <NoteDialog title="管理分类" className="note-category-manager" busy={busy} onClose={onClose} actions={<>
      <button type="button" className="note-dialog-button" disabled={busy} onClick={onClose}>取消</button>
      <button type="button" className="note-dialog-button is-primary" disabled={disabled} onClick={save}>
        {busy ? '处理中…' : '保存'}
      </button>
    </>}>
      <div className="note-category-manager-toolbar">
        <span>锚点分类的名称和可用状态随笔记变化。</span>
      </div>
      {loading && <p role="status">正在加载分类…</p>}
      {error && <p role="alert" className="note-category-manager-error">{error}</p>}
      {!loaded && !loading && <button type="button" className="note-dialog-button" onClick={() => void load()}>重试</button>}
      <div className="note-category-manager-list" ref={list}>
        {items.map((item, index) => <CategoryRow key={item.key} item={item}
          index={index} count={items.length} disabled={disabled} move={move}
          patch={patch => patchItem(item.key, patch)}
          onRemove={() => {
            if (writing.current || isUncategorized(item)) return
            if (isVirtualNoteCategory(item.key)) setRemoving(item)
          }} />)}
      </div>
    </NoteDialog>
    {removing && <NoteDialog title="移除旧分类" onClose={() => setRemoving(undefined)} actions={<>
      <button type="button" className="note-dialog-button" onClick={() => setRemoving(undefined)}>取消</button>
      <button type="button" className="note-dialog-button is-primary" onClick={confirmRemoval}>确认移除</button>
    </>}>
      <p>移除「{removing.label}」会解除所有笔记与它的绑定。没有其他分类的笔记会回到「未分类」，笔记本身会保留。</p>
    </NoteDialog>}
  </>
}

function CategoryRow({ item, index, count, disabled, patch, onRemove, move }: {
  item: NoteTypePaletteItem; index: number; count: number; disabled: boolean
  patch: (update: Partial<NoteTypePaletteItem>) => void
  onRemove: () => void; move: (from: number, to: number) => void
}) {
  const pinned = isUncategorized(item)
  const virtual = isVirtualNoteCategory(item.key)
  const usage = hasUsage(item) ? `已绑定 ${Math.ceil(Number(item.usageCount))}` : '未绑定'
  const color = pinned ? undefined : colorOf(item)
  const mapped = color && resolveMappedStandardColorInfo(color, { range: 2, method: 'cie76' })
  return <div className="note-category-manager-row">
    <button type="button" className="sortable-order-handle" aria-label={`调整 ${item.label} 的顺序`}
      title="拖拽或按上下方向键调整顺序" disabled={disabled || count < 2} onKeyDown={event => {
        if (!['ArrowUp', 'ArrowDown'].includes(event.key)) return
        event.preventDefault()
        move(index, index + (event.key === 'ArrowUp' ? -1 : 1))
      }}>⠿</button>
    <span className={`note-category-usage${hasUsage(item) ? ' is-used' : ''}`} title={virtual ? `旧分类 · ${usage}` : usage}>{virtual ? '旧 · ' : ''}{usage}</span>
    <input value={item.label} placeholder="分类名称" aria-label="分类名称" title={item.label}
      onChange={event => patch({ label: event.target.value })} readOnly={!virtual}
      disabled={disabled || pinned} style={color ? { backgroundColor: color, color: getReadableTextColor(fromHex(color)) } : undefined} />
    {color && mapped ? <StandardColorPicker value={color} onChange={value => patch({ color: value })} disabled={disabled}
      label={`选择 ${item.label} 的颜色并查看映射`}
      title={`当前颜色：${color}；最接近标准色：${mapped.mappedColor.displayName} · ${mapped.mappedColor.hex}；距离 ${mapped.distance.toFixed(2)}`}
      className="note-category-color" style={{ '--picker-color': color } as CSSProperties}>
      <span>{mapped.mappedColor.displayName}</span>
    </StandardColorPicker> : <small className="note-category-color-empty">无颜色</small>}
    <input value={item.description || ''} placeholder="分类说明" aria-label="分类说明"
      title={item.description || '分类说明，用于提升 AI 自动分类准确性'} disabled={disabled || pinned}
      onChange={event => patch({ description: event.target.value })} />
    <div className="note-category-row-actions">{virtual &&
      <button type="button" className="note-dialog-button" aria-label={`移除旧分类 ${item.label}`}
        disabled={disabled} onClick={onRemove}>移除</button>
    }</div>
  </div>
}

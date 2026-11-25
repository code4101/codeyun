import React, { useLayoutEffect, useRef, useState, type CSSProperties } from 'react'
import { mergeNoteCategoryPaletteItem } from '@/api/noteTypes'
import { StandardColorPicker } from '@/features/color-tools/components/StandardColorPicker'
import { fromHex, getReadableTextColor, resolveMappedStandardColorInfo } from '@/features/color-tools/colorToolkit'
import { useControlledSortable } from '@/utils/useControlledSortable'
import {
  createCustomNoteType, ensureNoteTypePaletteLoaded, getDefaultNodeTypeConfig, getEditableNoteTypePaletteItems,
  NOTE_CATEGORY_UNCATEGORIZED, normalizeNodeColor, saveNoteTypePalette, type NoteTypePaletteItem,
} from '../nodeConfig'
import { NoteDialog } from './NoteDialog'

const isUncategorized = (item: NoteTypePaletteItem) => item.key === NOTE_CATEGORY_UNCATEGORIZED
const hasUsage = (item: NoteTypePaletteItem) => Number(item.usageCount ?? 0) > 0
const colorOf = (item: NoteTypePaletteItem) => normalizeNodeColor(item.color) ?? getDefaultNodeTypeConfig(item.key).baseColor

function ordered(items: NoteTypePaletteItem[]) {
  return [...items].sort((a, b) => a.order - b.order || a.label.localeCompare(b.label, 'zh-Hans-CN'))
}

export function NoteTypeManagerDialog({ onClose, onSaved }: { onClose: () => void; onSaved: (message: string) => void }) {
  const [draft, setDraft] = useState<NoteTypePaletteItem[]>([])
  const [persistedKeys, setPersistedKeys] = useState(new Set<string>())
  const [loading, setLoading] = useState(true)
  const [loaded, setLoaded] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [merge, setMerge] = useState<{ source: NoteTypePaletteItem; target: NoteTypePaletteItem }>()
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
      setPersistedKeys(new Set(data.map(item => item.key)))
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
      if (!key || labels.has(key)) {
        setError(key ? `分类名称不能重复：${item.label}` : '分类名称不能为空')
        return
      }
      labels.add(key)
    }
    void write(() => saveNoteTypePalette(normalized), '分类配置已保存', '保存分类配置失败')
  }

  function confirmMerge() {
    if (!merge || writing.current) return
    setMerge(undefined)
    void write(async () => {
      await mergeNoteCategoryPaletteItem(merge.source.key, merge.target.key)
      await ensureNoteTypePaletteLoaded(true).catch(error => console.warn('分类已合并，刷新配置失败', error))
    }, '分类已合并', '合并分类失败')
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
        <button type="button" className="note-dialog-button" disabled={disabled} onClick={() => {
          setDraft(current => [...current, createCustomNoteType(`新分类${current.length + 1}`)])
        }}>新增分类</button>
        <span>拖拽调整顺序。名称不能重复。</span>
      </div>
      {loading && <p role="status">正在加载分类…</p>}
      {error && <p role="alert" className="note-category-manager-error">{error}</p>}
      {!loaded && !loading && <button type="button" className="note-dialog-button" onClick={() => void load()}>重试</button>}
      <div className="note-category-manager-list" ref={list}>
        {items.map((item, index) => <CategoryRow key={item.key} item={item}
          index={index} count={items.length} disabled={disabled} move={move}
          targets={items.filter(target => target.key !== item.key && persistedKeys.has(target.key))}
          patch={patch => patchItem(item.key, patch)}
          onMerge={target => setMerge({ source: item, target })}
          onRemove={() => {
            if (writing.current || isUncategorized(item)) return
            if (hasUsage(item)) setError('该分类已被文档使用。可以先合并到其他分类，再删除。')
            else setDraft(current => current.filter(entry => entry.key !== item.key))
          }} />)}
      </div>
    </NoteDialog>
    {merge && <NoteDialog title="合并分类" onClose={() => setMerge(undefined)} actions={<>
      <button type="button" className="note-dialog-button" onClick={() => setMerge(undefined)}>取消</button>
      <button type="button" className="note-dialog-button is-primary" onClick={confirmMerge}>确认合并</button>
    </>}>
      <p>把“{merge.source.label}”合并到“{merge.target.label}”后，已有文档会改用目标分类和颜色。</p>
    </NoteDialog>}
  </>
}

function CategoryRow({ item, index, count, disabled, targets, patch, onMerge, onRemove, move }: {
  item: NoteTypePaletteItem; index: number; count: number; disabled: boolean; targets: NoteTypePaletteItem[]
  patch: (update: Partial<NoteTypePaletteItem>) => void; onMerge: (target: NoteTypePaletteItem) => void
  onRemove: () => void; move: (from: number, to: number) => void
}) {
  const pinned = isUncategorized(item)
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
    <span className={`note-category-usage${hasUsage(item) ? ' is-used' : ''}`} title={usage}>{usage}</span>
    <input value={item.label} placeholder="分类名称" aria-label="分类名称" onChange={event => patch({ label: event.target.value })}
      disabled={disabled || pinned} style={color ? { backgroundColor: color, color: getReadableTextColor(fromHex(color)) } : undefined} />
    {color && mapped ? <StandardColorPicker value={color} onChange={value => patch({ color: value })} disabled={disabled}
      label={`选择 ${item.label} 的颜色并查看映射`}
      title={`当前颜色：${color}；最接近标准色：${mapped.mappedColor.displayName} · ${mapped.mappedColor.hex}；距离 ${mapped.distance.toFixed(2)}`}
      className="note-category-color" style={{ '--picker-color': color } as CSSProperties}>
      <span>{mapped.mappedColor.displayName}</span>
    </StandardColorPicker> : <small>无颜色</small>}
    <input value={item.description || ''} placeholder="分类说明" aria-label="分类说明"
      title={item.description || '分类说明，用于提升 AI 自动分类准确性'} disabled={disabled || pinned}
      onChange={event => patch({ description: event.target.value })} />
    <div className="note-category-row-actions">
      <select aria-label={`将 ${item.label} 合并到其他分类`} value=""
        disabled={disabled || pinned || !hasUsage(item) || !targets.length} onChange={event => {
          const target = targets.find(entry => entry.key === event.target.value)
          if (target) onMerge(target)
        }}>
        <option value="" disabled>并</option>
        {targets.map(target => <option key={target.key} value={target.key}>合并到 {target.label}</option>)}
      </select>
      <button type="button" className="note-dialog-button" aria-label={`删除 ${item.label}`} disabled={disabled || pinned}
        onClick={onRemove}>删</button>
    </div>
  </div>
}

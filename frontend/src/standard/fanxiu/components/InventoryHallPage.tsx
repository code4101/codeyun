import React, { useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import type { FanxiuInventoryItem, FanxiuInventoryType } from '@/api/fanxiu/inventory'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import { useCatalogPaneHeight } from '@/components/catalog/useCatalogPaneHeight'
import { FanxiuNotePane } from './FanxiuNotePane'
import {
  adjustInventoryQuality, INVENTORY_TYPES, normalizeInventoryDate, parseInventoryQuality, qualityLabel, shenlianLabel,
} from './inventoryHall'
import { useInventoryHall, type InventoryHallSource } from './useInventoryHall'
import './inventoryHall.css'

interface InventoryHallProps<Key extends string> {
  title: string
  draftKey: string | null
  paneKey: string
  notePath: string
  source: InventoryHallSource<Key>
  isCurrentAccount: () => boolean
}

function paneBounds(viewport: number) {
  const narrow = window.innerWidth < 960
  const available = Math.max(460, viewport - (narrow ? 170 : 130))
  const maximum = Math.max(240, available - (narrow ? 300 : 360))
  return { maximum, preferred: Math.min(maximum, Math.max(narrow ? 280 : 320, Math.floor(available * 0.7))) }
}

function selectInput(input: HTMLInputElement | null) {
  input?.focus()
  input?.select()
}

function blurOnEnter(event: KeyboardEvent<HTMLInputElement>) {
  if (event.key !== 'Enter' || event.nativeEvent.isComposing) return
  event.preventDefault()
  event.currentTarget.blur()
}

function InventoryStepper({ label, value, editable, increase, decrease, edit }: {
  label: string; value: string; editable: boolean; increase?: () => void; decrease?: () => void; edit?: () => void
}) {
  return <div className="inventory-stepper" onClick={event => event.stopPropagation()}>
    <span onDoubleClick={edit}>{value}</span>
    {editable && <div className="inventory-stepper-controls">
      <button type="button" aria-label={`提高${label}`} disabled={!increase} onClick={increase}>▴</button>
      <button type="button" aria-label={`降低${label}`} disabled={!decrease} onClick={decrease}>▾</button>
    </div>}
  </div>
}

function QualityCell({ row, canEdit, onChange, onInvalid }: {
  row: FanxiuInventoryItem; canEdit: boolean; onChange: (value: number | null) => void; onInvalid: () => void
}) {
  const [draft, setDraft] = useState<string | null>(null)
  const cancelled = useRef(false)
  const input = useRef<HTMLInputElement>(null)
  const label = qualityLabel(row.quality)
  const higher = adjustInventoryQuality(row.quality, 1)
  const lower = adjustInventoryQuality(row.quality, -1)
  const editing = draft !== null
  useLayoutEffect(() => {
    if (editing) selectInput(input.current)
  }, [editing])
  if (editing) return <input ref={input} aria-label="品质" value={draft} onClick={event => event.stopPropagation()}
    onChange={event => setDraft(event.target.value)} onBlur={event => {
      setDraft(null)
      if (cancelled.current) return
      const parsed = parseInventoryQuality(event.currentTarget.value)
      if (parsed === undefined) onInvalid()
      else onChange(parsed)
    }} onKeyDown={event => {
      if (event.key === 'Escape' && !event.nativeEvent.isComposing) {
        cancelled.current = true
        event.currentTarget.blur()
      } else blurOnEnter(event)
    }} />
  return <InventoryStepper label="品质" value={label} editable={canEdit}
    edit={canEdit ? () => { cancelled.current = false; setDraft(label) } : undefined}
    increase={higher === row.quality ? undefined : () => onChange(higher)}
    decrease={lower === row.quality ? undefined : () => onChange(lower)} />
}

function RankCell({ value, onChange }: { value: number; onChange: (value: number) => void }) {
  const [draft, setDraft] = useState<string | null>(null)
  return <input type="number" step={1} aria-label="阶级" value={draft ?? value}
    onClick={event => event.stopPropagation()} onChange={event => setDraft(event.target.value)}
    onKeyDown={blurOnEnter} onBlur={event => {
      const value = Number(event.currentTarget.value)
      if (Number.isFinite(value)) onChange(value)
      setDraft(null)
    }} />
}

function InventoryRows({ rows, canEdit, selectedId, renamingId, rename, select, update, remove, onInvalidQuality }: {
  rows: FanxiuInventoryItem[]
  canEdit: boolean
  selectedId?: string
  renamingId: string
  rename: (id: string) => void
  select: (row: FanxiuInventoryItem) => void
  update: (id: string, patch: Partial<FanxiuInventoryItem>) => void
  remove: (id: string) => void
  onInvalidQuality: () => void
}) {
  const nameInput = useRef<HTMLInputElement>(null)
  useLayoutEffect(() => {
    if (renamingId) selectInput(nameInput.current)
  }, [renamingId])
  const textField = (row: FanxiuInventoryItem, field: 'main_use' | 'acquisition', label: string): ReactNode =>
    canEdit ? <input type="text" aria-label={label} value={row[field]} onClick={event => event.stopPropagation()}
      onChange={event => update(row.id, { [field]: event.target.value })} /> : row[field]
  const headers = ['编号', '名称', '类型', '品质', '阶级', '神炼', '主要用途', '获取', '时间']
  if (canEdit) headers.push('操作')

  return <table className="inventory-table">
    <thead><tr>{headers.map(header => <th key={header} scope="col">{header}</th>)}</tr></thead>
    <tbody>
      {rows.length === 0 && <tr><td colSpan={headers.length} className="inventory-table-empty">暂无条目</td></tr>}
      {rows.map((row, index) => <tr key={row.id} data-selected={row.id === selectedId} onClick={() => select(row)}>
        <td>{index + 1}</td>
        <td>{canEdit && (!row.name.trim() || renamingId === row.id)
          ? <input type="text" ref={renamingId === row.id ? nameInput : undefined} placeholder="输入名称"
            aria-label="名称" value={row.name} onClick={event => event.stopPropagation()}
            onChange={event => update(row.id, { name: event.target.value })}
            onKeyDown={event => {
              if (event.key === 'Escape' && !event.nativeEvent.isComposing) event.currentTarget.blur()
              else blurOnEnter(event)
            }}
            onBlur={event => {
              update(row.id, { name: event.target.value.trim() })
              if (renamingId === row.id) rename('')
            }} />
          : <button type="button" className="inventory-item-name" aria-pressed={row.id === selectedId}
            onDoubleClick={canEdit ? () => rename(row.id) : undefined}
            onKeyDown={event => {
              if (!canEdit || event.key !== 'Delete') return
              event.preventDefault()
              remove(row.id)
            }}>{row.name || '-'}</button>}
        </td>
        <td>{canEdit ? <select aria-label="类型" value={row.type} onClick={event => event.stopPropagation()}
          onChange={event => update(row.id, { type: event.target.value as FanxiuInventoryType })}>
          {INVENTORY_TYPES.map(type => <option key={type} value={type}>{type}</option>)}
        </select> : row.type}</td>
        <td><QualityCell row={row} canEdit={canEdit} onChange={quality => update(row.id, { quality })} onInvalid={onInvalidQuality} /></td>
        <td>{canEdit ? <RankCell value={row.rank} onChange={rank => update(row.id, { rank })} /> : row.rank}</td>
        <td><InventoryStepper label="神炼" value={shenlianLabel(row.shenlian)} editable={canEdit}
          increase={() => update(row.id, { shenlian: row.shenlian + 1 })}
          decrease={row.shenlian ? () => update(row.id, { shenlian: row.shenlian - 1 }) : undefined} /></td>
        <td>{textField(row, 'main_use', '主要用途')}</td>
        <td>{textField(row, 'acquisition', '获取')}</td>
        <td>{canEdit ? <input type="date" aria-label="时间" value={row.date} onClick={event => event.stopPropagation()}
          onChange={event => update(row.id, { date: normalizeInventoryDate(event.target.value) })} /> : row.date}</td>
        {canEdit && <td><button type="button" className="inventory-delete" onClick={event => {
          event.stopPropagation()
          remove(row.id)
        }}>删除</button></td>}
      </tr>)}
    </tbody>
  </table>
}

export function InventoryHallPage<Key extends string>({ title, draftKey, paneKey, notePath, source, isCurrentAccount }: InventoryHallProps<Key>) {
  const hall = useInventoryHall(source, draftKey, isCurrentAccount)
  const [renamingId, rename] = useState('')
  const [invalidQuality, setInvalidQuality] = useState(false)
  const pane = useCatalogPaneHeight({
    storageKey: paneKey, minimum: 220,
    adaptiveHeight: viewport => paneBounds(viewport).preferred,
    maximumHeight: viewport => paneBounds(viewport).maximum,
  })
  const { selection, load, saveError } = hall
  const canEdit = Boolean(draftKey) && !load.loading && !load.error
  const panelError = load.error || saveError || (invalidQuality ? '品质格式无法识别' : '')

  return <div className="inventory-hall">
    <div className="inventory-hall-list" style={{ height: pane.height }}>
      <CatalogViewport label={title} className="inventory-hall-catalog">
        <div className="inventory-hall-main" aria-busy={load.loading}>
          <h1>{title}</h1>
          {load.loading && <p role="status">正在读取仓库…</p>}
          {panelError && <p role="alert">{panelError}</p>}
          {source.sections.map(({ key, title }) => <section key={key} className="inventory-card" aria-labelledby={`inventory-section-${key}`}>
            <header>
              <h2 id={`inventory-section-${key}`}>{title}</h2>
              {canEdit && <button type="button" onClick={() => rename(hall.addRow(key))}>＋ 新增条目</button>}
            </header>
            {!load.loading && !load.error && <InventoryRows rows={hall.snapshot[key]} canEdit={canEdit} selectedId={selection?.id}
              renamingId={renamingId} rename={rename}
              select={row => { setInvalidQuality(false); hall.selectRow(row) }}
              update={(id, patch) => { setInvalidQuality(false); hall.updateRow(key, id, patch) }}
              remove={id => { if (renamingId === id) rename(''); hall.removeRow(key, id) }}
              onInvalidQuality={() => setInvalidQuality(true)} />}
          </section>)}
        </div>
      </CatalogViewport>
      <div className="inventory-hall-separator" role="separator" aria-orientation="horizontal" aria-label="仓库列表高度"
        tabIndex={0} {...pane.separator} />
    </div>
    <section className="inventory-hall-document" aria-label="条目文档" aria-busy={selection?.loading}>
      {selection?.note
        ? <FanxiuNotePane key={selection.id} className="inventory-hall-note" note={selection.note}
          keepalivePath={`${notePath}/${encodeURIComponent(selection.id)}`}
          readonly={!canEdit || selection.note.can_edit === false}
          canSave={() => hall.canSaveNote(selection.id)}
          save={(note, patch) => hall.saveNote(selection.id, note, patch)}
          onChange={note => hall.onNoteChange(selection.id, note)} />
        : <div className="inventory-hall-empty">
          {selection?.error ? <p role="alert">{selection.error}</p>
            : <p role="status">{selection?.loading ? '文档加载中…' : selection ? '当前条目暂无文档' : '点击上方条目查看文档'}</p>}
        </div>}
    </section>
  </div>
}

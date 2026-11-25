import React, { useEffect, useRef, useState, type PointerEvent } from 'react'
import styles from './modelPool.module.css'

export interface ChatModelOption {
  id: string
  providerId: string
  providerLabel: string
  model: string
  label: string
  supportsVision: boolean
  supportsStream: boolean
}

interface ModelPoolProps {
  configured: boolean
  selected: readonly ChatModelOption[]
  available: readonly ChatModelOption[]
  add: (id: string) => void
  remove: (id: string) => void
  reorder: (sourceId: string, targetId: string) => void
  configure: () => void
}

function ModelPicker({ available, add, close }: Pick<ModelPoolProps, 'available' | 'add'> & { close: () => void }) {
  const [query, setQuery] = useState('')
  const [choice, setChoice] = useState('')
  const search = useRef<HTMLInputElement>(null)
  useEffect(() => search.current?.focus(), [])
  const words = query.toLowerCase().trim().split(/\s+/).filter(Boolean)
  const matches = available.filter(option => words.every(word => option.label.toLowerCase().includes(word)))
  const selectedId = (matches.find(option => option.id === choice) ?? matches[0])?.id ?? ''
  return <form onSubmit={event => {
    event.preventDefault()
    if (selectedId) { add(selectedId); close() }
  }} className={styles.picker} onKeyDown={event => {
    if (event.key === 'Escape') { event.stopPropagation(); close() }
  }}>
    <input type="search" ref={search} aria-label="搜索模型" placeholder="搜索提供方或模型" value={query}
      onChange={event => setQuery(event.currentTarget.value)} />
    {matches.length ? <select aria-label="选择模型" value={selectedId} onChange={event => setChoice(event.currentTarget.value)}>
      {matches.map(option => <option key={option.id} value={option.id}>{option.label}</option>)}
    </select> : <p role="status" className={styles.noMatch}>没有匹配的模型</p>}
    <div className={styles.controls}>
      <button type="submit" className={styles.primary} disabled={!selectedId}>添加</button>
      <button type="button" className={styles.button} onClick={close}>取消</button>
    </div>
  </form>
}

function targetModel(event: PointerEvent<HTMLButtonElement>) {
  return document.elementFromPoint(event.clientX, event.clientY)?.closest<HTMLElement>('[data-model-id]')?.dataset.modelId
}

export function ModelPool({ configured, selected, available, add, remove, reorder, configure }: ModelPoolProps) {
  const [picking, setPicking] = useState(false)
  const [dropTarget, setDropTarget] = useState('')
  const dragging = useRef<{ id: string; pointer: number } | null>(null)
  const opener = useRef<HTMLButtonElement>(null)

  function stopDrag(event: PointerEvent<HTMLButtonElement>) {
    if (event.pointerId !== dragging.current?.pointer) return
    dragging.current = null
    setDropTarget('')
  }

  if (!configured) return <div className={styles.emptyPool}>
    <p>还没有可用的聊天模型。</p>
    <button type="button" className={styles.primary} onClick={configure}>前往配置</button>
  </div>

  return <div className={styles.pool} aria-label="模型池">
    {selected.length ? <ol className={styles.list} aria-label="已选模型">
      {selected.map((option, index) => <li key={option.id} className={styles.row}
        data-model-id={option.id} data-drop={dropTarget === option.id || undefined}>
        <button type="button" className={styles.handle} aria-label={`调整 ${option.label} 的顺序`}
          title="拖动或按上下方向键调整顺序" disabled={selected.length < 2}
          onKeyDown={event => {
            const offset = event.key === 'ArrowUp' ? -1 : event.key === 'ArrowDown' ? 1 : 0
            if (!offset) return
            event.preventDefault()
            const target = selected[index + offset]
            if (target) reorder(option.id, target.id)
          }}
          onPointerDown={event => {
            if (!event.isPrimary || event.button !== 0) return
            dragging.current = { id: option.id, pointer: event.pointerId }
            event.currentTarget.setPointerCapture(event.pointerId)
          }}
          onPointerMove={event => {
            if (event.pointerId !== dragging.current?.pointer) return
            const target = targetModel(event)
            setDropTarget(target !== option.id ? target ?? '' : '')
          }}
          onPointerUp={event => {
            const drag = dragging.current
            if (!drag || event.pointerId !== drag.pointer) return
            const target = targetModel(event)
            if (target && target !== drag.id) reorder(drag.id, target)
            stopDrag(event)
          }}
          onPointerCancel={stopDrag} onLostPointerCapture={stopDrag}>⠿</button>
        <div className={styles.model}>
          <strong>{option.providerLabel}</strong><span className={styles.separator}>/</span><span>{option.model}</span>
        </div>
        <div className={styles.actions}>
          {!option.supportsVision && <span className={styles.tag}>仅文本</span>}
          <span className={styles.tag} data-stream={option.supportsStream}>{option.supportsStream ? '流式输出' : '整段返回'}</span>
          <button type="button" className={styles.remove} aria-label={`移除 ${option.label}`} onClick={() => remove(option.id)}>移除</button>
        </div>
      </li>)}
    </ol> : <p className={styles.emptySelection}>还没有加入模型。点击添加，再从模型池里选一个或多个。</p>}
    {picking && available.length > 0 ? <ModelPicker available={available} add={add} close={() => {
      setPicking(false)
      window.requestAnimationFrame(() => opener.current?.focus())
    }} /> : <div className={styles.controls}>
      <button type="button" ref={opener} className={styles.primary} disabled={!available.length} onClick={() => setPicking(true)}>添加</button>
    </div>}
  </div>
}


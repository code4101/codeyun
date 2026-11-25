import React, { useEffect, useRef } from 'react'
import type Sortable from 'sortablejs'
import {
  createDefaultGallerySortProgram, createGallerySortRule, formatGallerySortSummary,
  getGallerySortFieldLabel, type GallerySortField, type GallerySortProgram, type GallerySortRule,
} from '@/features/media/imageGalleryModel'
import styles from './imageBrowser.module.css'

const fields: GallerySortField[] = [
  'random', 'duplicate_cluster', 'weight', 'modified_at', 'size', 'duration', 'relative_path',
  'name', 'folder_path', 'kind', 'resolution_area', 'width', 'height',
]

export function GallerySortControls({ program, onChange }: {
  program: GallerySortProgram
  onChange: (program: GallerySortProgram) => void
}) {
  const list = useRef<HTMLDivElement | null>(null)
  const programRef = useRef(program)
  const changeRef = useRef(onChange)
  programRef.current = program
  changeRef.current = onChange

  function moveRule(from: number, to: number) {
    const rules = [...programRef.current.rules]
    if (from === to || to < 0 || to >= rules.length) return
    const [rule] = rules.splice(from, 1)
    if (!rule) return
    rules.splice(to, 0, rule)
    changeRef.current({ rules })
  }

  useEffect(() => {
    const node = list.current
    if (!node || program.rules.length < 2) return
    let disposed = false
    let sortable: Sortable | undefined
    void import('sortablejs').then(({ default: SortableModule }) => {
      if (disposed) return
      sortable = SortableModule.create(node, {
        animation: 150,
        handle: '[data-sort-handle]',
        onEnd({ item, oldIndex, newIndex }) {
          if (oldIndex == null || newIndex == null || oldIndex === newIndex) return
          // React owns the row order. Restore it before applying the new rules.
          item.remove()
          node.insertBefore(item, node.children[oldIndex] ?? null)
          moveRule(oldIndex, newIndex)
        },
      })
    }).catch(() => { /* Keyboard reordering remains available. */ })
    return () => { disposed = true; sortable?.destroy() }
  }, [program.rules.length])

  function updateRule(index: number, changes: Partial<GallerySortRule>) {
    onChange({ rules: program.rules.map((rule, position) => position === index ? { ...rule, ...changes } : rule) })
  }

  return <section className={styles.filterGroup} aria-label="排序规则">
    <h3>排序规则</h3>
    <p className={styles.hint}>{formatGallerySortSummary(program)}</p>
    <div ref={list} className={styles.sortList}>
      {program.rules.map((rule, index) => <div key={index} className={styles.sortRule}>
        <button type="button" data-sort-handle aria-label={`移动规则 ${index + 1}`}
          title="拖动或使用上下方向键调整顺序"
          onKeyDown={event => {
            if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return
            event.preventDefault()
            const to = index + (event.key === 'ArrowUp' ? -1 : 1)
            moveRule(index, to)
            list.current?.children[to]?.querySelector<HTMLElement>('[data-sort-handle]')?.focus()
          }}>{index + 1}</button>
        <select aria-label={`规则 ${index + 1} 字段`} value={rule.field}
          onChange={event => updateRule(index, { field: event.target.value as GallerySortField })}>
          {fields.map(field => <option key={field} value={field}>{getGallerySortFieldLabel(field)}</option>)}
        </select>
        <select aria-label={`规则 ${index + 1} 方向`} value={rule.direction}
          onChange={event => updateRule(index, { direction: event.target.value === 'asc' ? 'asc' : 'desc' })}>
          <option value="asc">升序</option>
          <option value="desc">降序</option>
        </select>
        <button type="button" className={styles.iconButton} aria-label={`删除规则 ${index + 1}`}
          onClick={() => onChange({ rules: program.rules.filter((_, position) => position !== index) })}>×</button>
      </div>)}
    </div>
    <div className={styles.actions}>
      <button type="button" onClick={() => onChange({
        rules: [...program.rules, createGallerySortRule(
          fields.find(field => !program.rules.some(rule => rule.field === field)) ?? 'modified_at',
        )],
      })}>添加</button>
      <button type="button" onClick={() => onChange(createDefaultGallerySortProgram())}>恢复默认</button>
    </div>
  </section>
}

import React, { useEffect, useLayoutEffect, useRef, useState } from 'react'
import type Sortable from 'sortablejs'
import { getFanxiuKernelSchedulerTimeSequence, saveFanxiuKernelSchedulerTimeSequence, type FanxiuKernelSchedulerTimeSequenceGroup } from '@/api/fanxiu/scheduler'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import { useCatalogAction } from '@/components/catalog/useCatalogAction'
import { useCatalogResource } from '@/components/catalog/useCatalogResource'
import './schedulerTimeSequence.css'

export function SchedulerTimeSequence({ close, saved }: { close: () => void; saved: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const resource = useCatalogResource(getFanxiuKernelSchedulerTimeSequence)
  const action = useCatalogAction()
  const [draft, setDraft] = useState<FanxiuKernelSchedulerTimeSequenceGroup[] | null>(null)
  const groups = draft ?? resource.data?.groups ?? []
  useLayoutEffect(() => { dialog.current?.showModal() }, [])

  function reorder(key: string, from: number, to: number) {
    if (action.busy || from === to) return
    setDraft(previous => (previous ?? groups).map(group => {
      if (group.key !== key || from < 0 || to < 0 || from >= group.items.length || to >= group.items.length) return group
      const items = group.items.slice()
      const [moved] = items.splice(from, 1)
      items.splice(to, 0, moved)
      return { ...group, items }
    }))
  }

  function save() {
    void action.run(async signal => {
      await saveFanxiuKernelSchedulerTimeSequence(groups.map(({ key, items }) => ({ key, task_ids: items.map(item => item.task_id) })), signal)
      signal.throwIfAborted()
      saved()
    })
  }

  return <dialog ref={dialog} className="scheduler-sequence" aria-label="触发时间编排" onClose={close}
    onCancel={event => { if (action.busy) event.preventDefault() }}>
    <h2>触发时间编排</h2>
    <p className="sequence-help">作业的原始触发时间相同时，第一项按原时间触发，后续每项顺延一分钟。</p>
    {resource.loading && <p role="status">正在读取时间编排</p>}
    {resource.error && <p role="alert">{resource.error} <button type="button" onClick={resource.retry}>重试</button></p>}
    {action.error && <p role="alert">{action.error}</p>}
    {resource.data && !groups.length && <p>当前没有并列的触发时间</p>}
    {groups.length > 0 && <CatalogViewport className="sequence-groups" label="同一触发时间的作业">
      {groups.map(group => <SequenceGroup key={group.key} group={group} disabled={action.busy} reorder={reorder} />)}
    </CatalogViewport>}
    <footer>
      <button type="button" disabled={action.busy} onClick={close}>取消</button>
      <button type="button" disabled={!groups.length || action.busy} onClick={save}>{action.busy ? '正在保存…' : '保存编排'}</button>
    </footer>
  </dialog>
}

function SequenceGroup({ group, disabled, reorder }: {
  group: FanxiuKernelSchedulerTimeSequenceGroup
  disabled: boolean
  reorder: (key: string, from: number, to: number) => void
}) {
  const list = useRef<HTMLDivElement>(null)
  const sortable = useRef<Sortable | null>(null)
  const onReorder = useRef(reorder)
  useLayoutEffect(() => { onReorder.current = reorder }, [reorder])

  useEffect(() => {
    const element = list.current
    if (!element) return
    let disposed = false
    void import('sortablejs').then(({ default: Sortable }) => {
      if (disposed) return
      sortable.current = Sortable.create(element, {
        handle: '.sequence-handle', animation: 150, disabled,
        onEnd({ item, oldIndex, newIndex }) {
          if (oldIndex == null || newIndex == null || oldIndex === newIndex) return
          // Restore DOM order before React reconciles the new sequence.
          const siblings = Array.from(element.children).filter(child => child !== item)
          element.insertBefore(item, siblings[oldIndex] ?? null)
          onReorder.current(group.key, oldIndex, newIndex)
        },
      })
      element.dataset.dragReady = 'true'
    }).catch(() => { /* Keyboard reordering remains available. */ })
    return () => {
      disposed = true
      sortable.current?.destroy()
      sortable.current = null
      delete element.dataset.dragReady
    }
  }, [group.key, disabled])

  return <section className="sequence-group">
    <h3>{group.original_time}</h3>
    <div ref={list}>
      {group.items.map((item, index) => <div className="sequence-row" key={item.task_id}>
        <button className="sequence-handle" type="button" disabled={disabled} title="拖动或用上下方向键调整顺序"
          aria-label={`调整${item.task_label}顺序`} onKeyDown={event => {
            if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return
            event.preventDefault()
            reorder(group.key, index, index + (event.key === 'ArrowUp' ? -1 : 1))
          }}>⠿</button>
        <span className="sequence-label">{item.task_label}</span>
        <span className="sequence-order">顺序 {index + 1}</span>
      </div>)}
    </div>
  </section>
}

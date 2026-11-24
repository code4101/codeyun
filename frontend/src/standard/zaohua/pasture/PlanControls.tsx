import React, { useLayoutEffect, useRef, useState } from 'react'
import type { SavedPlan } from './pastureState'

export function SavedPlans({ plans, selected, load, remove }: {
  plans: SavedPlan[]; selected: string; load: (plan: SavedPlan) => void; remove: (plan: SavedPlan) => void
}) {
  return <aside className="saved-plans" aria-label="已保存方案">
    <div className="saved-plans-title">已保存方案</div>
    {plans.map(plan => <div key={plan.id} className={`saved-plan-row${selected === plan.id ? ' active' : ''}`}>
      <button type="button" className="saved-plan-info" aria-pressed={selected === plan.id} onClick={() => load(plan)}>
        <b>{plan.name}</b>
        <small>{plan.realm} · {plan.productionType === 'herb' ? '灵田布局' : '灵池布局'} · {Math.round(plan.solution.total_value)}倍</small>
      </button>
      <button type="button" className="saved-plan-delete" aria-label={`删除方案${plan.name}`} onClick={() => remove(plan)}>−</button>
    </div>)}
  </aside>
}

export function PlanDialog({ prompt, cancel, confirm }: {
  prompt: { kind: 'save' | 'delete'; name: string }; cancel: () => void; confirm: (name: string) => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [name, setName] = useState(prompt.name)
  const saving = prompt.kind === 'save'
  const title = saving ? '保存方案' : '删除方案'
  useLayoutEffect(() => {
    const element = dialog.current
    element?.showModal()
    return () => element?.close()
  }, [])

  return <dialog className="plan-dialog" ref={dialog} aria-label={title} onCancel={event => { event.preventDefault(); cancel() }}>
    <form onSubmit={event => { event.preventDefault(); if (name.trim()) confirm(name.trim()) }}>
      <h2>{title}</h2>
      {saving ? <label>方案名称<input autoFocus required value={name} onChange={event => setName(event.target.value)} /></label>
        : <p>删除「{prompt.name}」？</p>}
      <div className="action-row">
        <button type="button" autoFocus={!saving} onClick={cancel}>取消</button>
        <button className="primary" type="submit" disabled={!name.trim()}>{saving ? '保存' : '删除'}</button>
      </div>
    </form>
  </dialog>
}

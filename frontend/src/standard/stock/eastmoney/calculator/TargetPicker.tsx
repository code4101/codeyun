import React, { useId, useLayoutEffect, useRef, useState } from 'react'
import type { EastmoneyCalculatorTarget } from '@/api/eastmoney'
import { targetKey } from './calculatorModel'

export function TargetPicker({ targets, close, choose }: {
  targets: EastmoneyCalculatorTarget[]; close: () => void; choose: (target: EastmoneyCalculatorTarget) => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const input = useRef<HTMLInputElement>(null)
  const id = useId()
  const [search, setSearch] = useState('')
  const [selection, setSelection] = useState('')
  const needle = search.trim().toLowerCase()
  const matches = targets.filter(target => `${targetKey(target)} ${target.name}`.toLowerCase().includes(needle))
  const target = matches.find(item => targetKey(item) === selection) ?? matches[0]
  useLayoutEffect(() => {
    const element = dialog.current
    element?.showModal()
    input.current?.focus()
    return () => { if (element?.open) element.close() }
  }, [])

  return <dialog ref={dialog} className="calculator-dialog" aria-labelledby={id} onClose={event => {
    if (!event.currentTarget.open) close()
  }}>
    <h2 id={id}>选择股票</h2>
    <form onSubmit={event => { event.preventDefault(); if (target) choose(target) }}>
      <input ref={input} type="search" aria-label="搜索股票" value={search} placeholder="搜索名称或代码"
        onChange={event => setSearch(event.currentTarget.value)} />
      <select className="target-select" aria-label="股票" value={target ? targetKey(target) : ''} disabled={!target}
        onChange={event => setSelection(event.currentTarget.value)}>
        {matches.length ? matches.map(item => <option key={targetKey(item)} value={targetKey(item)}>
          {targetKey(item)} {item.name}
        </option>) : <option value="">没有匹配的股票</option>}
      </select>
      <div className="page-actions">
        <button type="button" onClick={() => dialog.current?.close()}>取消</button>
        <button type="submit" disabled={!target}>新建</button>
      </div>
    </form>
  </dialog>
}

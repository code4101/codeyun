import React, { useRef, useState } from 'react'
import { BatchProfileChart } from './BatchProfileChart'
import type { BatchProfileModel, buildBatchSecurityOptions } from './batchProfileModel'

type SecurityOptions = ReturnType<typeof buildBatchSecurityOptions>

export function SyncBatchSection({ profile, quote, options, selected, select, loading, error, retry }: {
  profile: BatchProfileModel | null
  quote: string
  options: SecurityOptions
  selected: string
  select: (key: string) => void
  loading: boolean
  error: string
  retry: () => void
}) {
  return <section className="batch-profile-section" aria-busy={loading}>
    <div className="batch-profile-header">
      <div className="batch-profile-title">
        <strong>批次剖面</strong>
        {profile && <span>{profile.market}.{profile.code} {profile.name}</span>}
        {quote && <span className="batch-quote-status">{quote}</span>}
      </div>
      <div className="batch-profile-legend" aria-hidden="true">
        <span className="is-held">持仓</span><span className="is-sold">已卖</span>
        <span className="is-profit">盈利</span><span className="is-loss">亏损</span><span className="is-fee">费用</span>
      </div>
      <SecurityPicker options={options} selected={selected} select={select} />
    </div>
    {profile ? <BatchProfileChart profile={profile} /> : error
      ? <p role="alert" className="page-alert">{error} <button type="button" onClick={retry}>重试</button></p>
      : <p className="sync-empty" role="status">{loading ? '正在加载批次数据' : '暂无可视化批次数据'}</p>}
  </section>
}

function securityLabel(option: SecurityOptions[number]) {
  return `${option.market}.${option.code} ${option.name}`
}

function SecurityPicker({ options, selected, select }: {
  options: SecurityOptions; selected: string; select: (key: string) => void
}) {
  const trigger = useRef<HTMLButtonElement>(null)
  const [open, setOpen] = useState(false)
  const [search, setSearch] = useState('')
  const current = options.find(option => option.key === selected)
  const term = search.trim().toLowerCase()
  const matches = options.filter(option => securityLabel(option).toLowerCase().includes(term))

  function choose(key: string) {
    select(key)
    trigger.current?.focus()
    setOpen(false)
  }

  return <div className="batch-security-picker" onBlur={event => {
    if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false)
  }} onKeyDown={event => {
    if (event.key === 'Escape' && open) {
      event.stopPropagation()
      trigger.current?.focus()
      setOpen(false)
    }
  }}>
    <button className="batch-security-select" ref={trigger} type="button" aria-expanded={open}
      aria-label="选择股票" disabled={!options.length} onClick={() => { setSearch(''); setOpen(!open) }}>
      {current ? securityLabel(current) : '选择股票'}
    </button>
    {open && options.length > 0 && <div className="batch-security-options">
      <form onSubmit={event => { event.preventDefault(); if (matches[0]) choose(matches[0].key) }}>
        <input type="search" aria-label="搜索股票" autoFocus placeholder="搜索名称或代码" value={search}
          onChange={event => setSearch(event.currentTarget.value)} />
      </form>
      <div className="batch-security-list">
        {matches.map(option => <button key={option.key} type="button" aria-pressed={option.key === selected}
          onClick={() => choose(option.key)}>{securityLabel(option)}</button>)}
        {!matches.length && <p>没有匹配的股票</p>}
      </div>
    </div>}
  </div>
}

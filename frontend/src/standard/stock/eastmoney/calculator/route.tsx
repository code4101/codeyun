import React, { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react'
import {
  fetchAllEastmoneyTradeRecords, fetchEastmoneyCalculatorWorkspace, saveEastmoneyCalculatorWorkspace,
  type EastmoneyCalculatorItem, type EastmoneyCalculatorWorkspace,
} from '@/api/eastmoney'
import { useCatalogResource } from '@/components/catalog/useCatalogResource'
import type { AccountSession } from '@/features/account/accountSession'
import type { ReactRouteServices } from '@/router/reactRoute'
import { CalculatorCard } from './CalculatorCard'
import { createId, indexHistory, legacyCalculators, legacyKey, targetKey } from './calculatorModel'
import { calculatorSaveQueue } from './saveQueue'
import { TargetPicker } from './TargetPicker'
import { useCalculatorQuotes } from './useCalculatorQuotes'
import './calculator.css'

export default function EastmoneyCalculator({ account }: ReactRouteServices) {
  const session = useSyncExternalStore(account.subscribe, account.getSnapshot)
  return session.token ? <CalculatorWorkspace key={account.getGeneration()} account={account} /> : null
}

function CalculatorWorkspace({ account }: { account: AccountSession }) {
  const [queue] = useState(() => calculatorSaveQueue(account))
  const read = useCallback(async (signal: AbortSignal) => {
    await queue.flush()
    signal.throwIfAborted()
    const workspace = await fetchEastmoneyCalculatorWorkspace(signal)
    const draft = queue.getPending()
    if (draft) return { ...workspace, items: draft }
    if (workspace.items.length) return workspace
    let raw: string | null = null
    try { raw = localStorage.getItem(legacyKey) } catch { /* optional legacy storage */ }
    const items = legacyCalculators(raw, workspace)
    if (!items.length) return workspace
    const saved = await saveEastmoneyCalculatorWorkspace(items, signal)
    signal.throwIfAborted()
    try {
      if (localStorage.getItem(legacyKey) === raw) localStorage.removeItem(legacyKey)
    } catch { /* a server copy now exists */ }
    return saved
  }, [queue])
  const resource = useCatalogResource(read)
  return <main className="stock-calculator-page">
    <header className="page-header"><h1>计算器</h1></header>
    {resource.loading && <p role="status">正在读取计算器数据</p>}
    {resource.error && <p role="alert">{resource.error}{' '}<button type="button" onClick={resource.retry}>重试</button></p>}
    {resource.data && <Editor workspace={resource.data} queue={queue} />}
  </main>
}

function Editor({ workspace, queue }: {
  workspace: EastmoneyCalculatorWorkspace; queue: ReturnType<typeof calculatorSaveQueue>
}) {
  const [items, setItems] = useState(workspace.items)
  const draft = useRef(items)
  const state = useSyncExternalStore(queue.subscribe, queue.getSnapshot)
  const [picker, setPicker] = useState(false)
  const history = useCatalogResource(fetchAllEastmoneyTradeRecords)
  const indexed = useMemo(() => indexHistory(history.data ?? []), [history.data])
  const { quotes, forTarget } = useCalculatorQuotes(items)
  const used = new Set(items.map(targetKey))
  const available = workspace.targets.filter(item => !used.has(targetKey(item)))

  // The account-owned queue finishes same-account navigation saves, while its
  // account subscription cancels the queue immediately on a session change.
  useEffect(() => () => { void queue.flush() }, [queue])

  function edit(transform: (current: EastmoneyCalculatorItem[]) => EastmoneyCalculatorItem[]) {
    const next = transform(draft.current)
    draft.current = next
    setItems(next)
    queue.schedule(next)
  }

  return <>
    <div className="page-actions">
      <button type="button" disabled={!available.length} onClick={() => setPicker(true)}>+ 新建</button>
      {state === 'saving' && <span role="status">正在保存</span>}
      {state === 'error' && <span className="save-error" role="alert">自动保存失败{' '}
        <button type="button" onClick={() => void queue.flush()}>重试保存</button>
      </span>}
    </div>
    {history.error && <p role="alert">历史成交读取失败 · {history.error}{' '}
      <button type="button" onClick={history.retry}>重试</button>
    </p>}
    <div className="calculator-list">
      {!items.length && <p>暂无计算器</p>}
      {items.map(item => {
        const key = targetKey(item)
        return <CalculatorCard key={item.id} item={item}
          trades={indexed.trades.get(key) ?? []} rate={indexed.rates.get(key)} quote={quotes.get(key)} loadingTrades={history.loading}
          change={value => edit(current => current.map(row => row.id === item.id ? { ...row, base_price: value } : row))}
          remove={() => {
            if (window.confirm(`确定删除「${item.name}（${key}）」？`)) edit(current => current.filter(row => row.id !== item.id))
          }} />
      })}
    </div>
    {picker && <TargetPicker targets={available} close={() => setPicker(false)} choose={target => {
      const key = targetKey(target)
      if (draft.current.some(item => targetKey(item) === key)) return
      const trades = workspace.history_by_target[key] ?? []
      edit(current => [...current, { ...target, id: createId(), base_price: trades[0]?.price ?? '', trades }])
      void forTarget(target)
      setPicker(false)
    }} />}
  </>
}

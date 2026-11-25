import React, { useCallback, useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore, type ChangeEvent } from 'react'
import { errorMessage, http } from '@/api/httpErrors'
import type { ReactRouteServices } from '@/router/reactRoute'
import { SoulItemRow } from './SoulItemRow'
import { SoulResults, SoulScoreGuide } from './SoulResults'
import { boardSize, exampleLayout, layoutStorageKey, newSoul, parseLayout, projectDefault, restoreLayout, type DefaultSoulLayout, type SoulLayout } from './soulLayout'
import { useSoulSolver } from './useSoulSolver'
import './soulCalculator.css'

type Confirmation = { message: string; apply: () => void }

function ConfirmLayout({ action, dismiss }: { action: Confirmation; dismiss: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  useLayoutEffect(() => { dialog.current?.showModal() }, [])
  return <dialog ref={dialog} className="soul-confirm" aria-labelledby="soul-confirm-title" onClose={dismiss}>
    <h2 id="soul-confirm-title">确认覆盖布局</h2>
    <p>{action.message}</p>
    <footer>
      <button type="button" autoFocus onClick={() => dialog.current?.close()}>取消</button>
      <button type="button" onClick={() => { dialog.current?.close(); action.apply() }}>确定</button>
    </footer>
  </dialog>
}

export default function SoulCalculatorRoute({ account }: ReactRouteServices) {
  const generation = useSyncExternalStore(account.subscribe, account.getGeneration)
  return <SoulCalculator key={generation} signedIn={Boolean(account.getSnapshot().token)} />
}

function SoulCalculator({ signedIn }: { signedIn: boolean }) {
  const [restored] = useState(restoreLayout)
  const [layout, setLayout] = useState<SoulLayout>(() => restored ?? { rows: 5, cols: 6, items: [] })
  const [loading, setLoading] = useState(!restored && signedIn)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [confirmation, setConfirmation] = useState<Confirmation | null>(null)
  const file = useRef<HTMLInputElement>(null)
  const request = useRef<AbortController | null>(null)
  const mounted = useRef(false)
  const { solve, clear, solution, calculating, error: solveError } = useSoulSolver()

  const loadDefault = useCallback(async (reset: boolean) => {
    request.current?.abort()
    const controller = new AbortController()
    request.current = controller
    setError('')
    setNotice('')
    setLoading(true)
    try {
      const next = signedIn
        ? projectDefault((await http.get<DefaultSoulLayout>('/fanxiu/beast-spirit/default-layout', { signal: controller.signal })).data)
        : exampleLayout()
      if (controller.signal.aborted) return
      setLayout(next)
      if (reset) {
        try { localStorage.removeItem(layoutStorageKey) } catch { /* Keep the loaded layout for this visit. */ }
        setNotice(signedIn ? '已恢复最新默认布局' : '已恢复示例布局')
      }
      if (next.items.length) solve(next)
      else clear()
    } catch (failure) {
      if (controller.signal.aborted) return
      setError(errorMessage(failure) || '默认布局加载失败')
      if (!reset) {
        const example = exampleLayout()
        setLayout(example)
        solve(example)
      }
    } finally {
      if (!controller.signal.aborted) setLoading(false)
    }
  }, [signedIn, clear, solve])

  useLayoutEffect(() => {
    mounted.current = true
    return () => { mounted.current = false; request.current?.abort() }
  }, [])

  useEffect(() => {
    if (!restored) void loadDefault(false)
    else if (restored.items.length) solve(restored)
  }, [restored, loadDefault, solve])

  function update(next: SoulLayout) {
    setLayout(next)
    setNotice('')
    setError('')
    clear()
    try { localStorage.setItem(layoutStorageKey, JSON.stringify(next)) } catch { /* Keep the current editor usable. */ }
  }

  function move(id: string, destination: number) {
    const from = layout.items.findIndex(item => item.id === id)
    if (from < 0 || destination < 0 || destination >= layout.items.length || from === destination) return
    const items = layout.items.slice()
    const [item] = items.splice(from, 1)
    items.splice(destination, 0, item!)
    update({ ...layout, items })
  }

  async function importLayout(event: ChangeEvent<HTMLInputElement>) {
    const selected = event.target.files?.[0]
    event.target.value = ''
    if (!selected) return
    try {
      const next = parseLayout(JSON.parse(await selected.text()))
      if (!mounted.current) return
      if (!next) { setError('文件格式错误'); return }
      setConfirmation({ message: '导入将覆盖当前布局，确定吗？', apply: () => {
        update(next)
        if (next.items.length) solve(next)
        setNotice('导入成功')
      } })
    } catch {
      if (mounted.current) setError('导入失败，请选择有效的 JSON 文件')
    }
  }

  function exportLayout() {
    const url = URL.createObjectURL(new Blob([JSON.stringify(layout)], { type: 'application/json' }))
    const link = document.createElement('a')
    link.href = url
    link.download = `凡修兽魂数据_${new Date().toISOString().slice(0, 10)}.json`
    link.click()
    window.setTimeout(() => URL.revokeObjectURL(url), 0)
  }

  return <main className="soul-calculator">
    <header className="soul-toolbar">
      <h1>凡修兽魂计算器 v7.2</h1>
      <div>
        <button type="button" disabled={loading} onClick={exportLayout}>导出</button>
        <button type="button" disabled={loading} onClick={() => file.current?.click()}>导入</button>
        <button type="button" disabled={loading} onClick={() => setConfirmation({
          message: signedIn ? '确定丢弃本地布局并恢复最新默认布局吗？' : '确定丢弃本地布局并恢复示例布局吗？',
          apply: () => void loadDefault(true),
        })}>重置布局</button>
        <input hidden type="file" ref={file} accept=".json,application/json" onChange={event => void importLayout(event)} />
      </div>
    </header>
    {loading && <p role="status">正在加载默认布局…</p>}
    {(error || solveError) && <p role="alert">{error || solveError}</p>}
    {notice && <p role="status">{notice}</p>}
    <div className="soul-workspace">
      <fieldset className="soul-controls" disabled={loading} aria-label="背包配置">
        <div className="soul-dimensions">
          <label>行数 <input type="number" min="1" max="10" value={layout.rows}
            onChange={event => update({ ...layout, rows: boardSize(event.target.value, 5) })} /></label>
          <label>列数 <input type="number" min="1" max="10" value={layout.cols}
            onChange={event => update({ ...layout, cols: boardSize(event.target.value, 6) })} /></label>
        </div>
        <div className="soul-row soul-row-heading" aria-hidden="true">
          <span>#</span><span>兽魂形状</span><span>评分</span><span>操作</span>
        </div>
        {layout.items.map((item, index) => <SoulItemRow key={item.id} item={item} index={index}
          update={next => update({ ...layout, items: layout.items.map(row => row.id === item.id ? next : row) })}
          remove={() => update({ ...layout, items: layout.items.filter(row => row.id !== item.id) })}
          moveBefore={(id, before) => move(id, layout.items.findIndex(row => row.id === before))}
          moveBy={(id, step) => move(id, index + step)} />)}
        <div className="soul-actions">
          <button type="button" onClick={() => update({ ...layout, items: [...layout.items, newSoul()] })}>＋ 添加兽魂</button>
          <button type="button" className="soul-primary" disabled={calculating}
            onClick={() => solve(layout)}>计算最优解</button>
          {calculating && <button type="button" onClick={clear}>停止计算</button>}
        </div>
      </fieldset>
      <SoulResults solution={solution} calculating={calculating} />
    </div>
    <SoulScoreGuide />
    {confirmation && <ConfirmLayout action={confirmation} dismiss={() => setConfirmation(null)} />}
  </main>
}

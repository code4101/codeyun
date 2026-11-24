import React, { useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { exportPreparation, loadPreparation, reviewPreparation, type PreparationOverview, type PreparationPacket } from '@/api/notesPreparation'
import { errorMessage } from '@/api/httpErrors'
import type { ReactRouteServices } from '@/router/reactRoute'
import { PreparationDetail } from './PreparationDetail'
import { confidenceLabels, decisionLabels, downloadFile, formatTimestamp, prepareDownload } from './preparationData'
import './preparation.css'

export default function NotesPreparation({ account }: ReactRouteServices) {
  useSyncExternalStore(account.subscribe, account.getSnapshot)
  const generation = account.getGeneration()
  return <PreparationWorkspace key={generation} account={account} generation={generation} />
}

function PreparationWorkspace({ account, generation }: Pick<ReactRouteServices, 'account'> & { generation: number }) {
  const [data, setData] = useState<PreparationOverview>({ snapshot: null, packets: [], runs: [] })
  const [selectedId, setSelectedId] = useState('')
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState('all')
  const [confidence, setConfidence] = useState('candidates')
  const [busy, setBusy] = useState(true)
  const [saving, setSaving] = useState(false)
  const [downloading, setDownloading] = useState<'all' | 'packet' | null>(null)
  const [loadError, setLoadError] = useState('')
  const [feedback, setFeedback] = useState<{ text: string; error?: boolean } | null>(null)
  const readRequest = useRef<AbortController | null>(null)
  const saveRequest = useRef<AbortController | null>(null)
  const downloadRequest = useRef<AbortController | null>(null)
  const isCurrent = useCallback((request: AbortController) =>
    !request.signal.aborted && account.getGeneration() === generation, [account, generation])

  const refresh = useCallback(async () => {
    if (readRequest.current || saveRequest.current || account.getGeneration() !== generation) return
    const request = new AbortController()
    readRequest.current = request
    setBusy(true)
    setLoadError('')
    try {
      const overview = await loadPreparation(request.signal)
      if (!isCurrent(request)) return
      setData(overview)
      setSelectedId(previous => overview.packets.some(packet => packet.id === previous) ? previous
        : overview.packets.find(packet => packet.confidence !== 'uncertain')?.id ?? '')
    } catch (error) {
      if (isCurrent(request)) setLoadError(errorMessage(error))
    } finally {
      if (readRequest.current === request) {
        readRequest.current = null
        setBusy(false)
      }
    }
  }, [account, generation, isCurrent])

  useEffect(() => {
    void refresh()
    const timer = window.setInterval(() => { if (!document.hidden) void refresh() }, 30000)
    return () => {
      window.clearInterval(timer)
      for (const request of [readRequest, saveRequest, downloadRequest]) {
        request.current?.abort()
        request.current = null
      }
    }
  }, [refresh])

  async function saveReview(packetId: string, decision: string, note: string) {
    if (saveRequest.current || readRequest.current || account.getGeneration() !== generation) return
    const request = new AbortController()
    saveRequest.current = request
    setSaving(true)
    setFeedback(null)
    try {
      const reviewed = await reviewPreparation(packetId, decision, note, request.signal)
      if (!isCurrent(request)) return
      setData(previous => ({ ...previous, packets: previous.packets.map(packet => packet.id === packetId
        ? { ...packet, decision: reviewed.decision, human_note: reviewed.human_note } : packet) }))
      setFeedback({ text: '已保存查看标签' })
    } catch {
      if (isCurrent(request)) setFeedback({ text: '标签保存失败', error: true })
    } finally {
      if (saveRequest.current === request) {
        saveRequest.current = null
        setSaving(false)
      }
    }
  }

  async function download(packet?: PreparationPacket) {
    if (downloadRequest.current || account.getGeneration() !== generation) return
    const request = new AbortController()
    downloadRequest.current = request
    setDownloading(packet ? 'packet' : 'all')
    setFeedback(null)
    try {
      const blob = packet ? await prepareDownload(packet, request.signal) : await exportPreparation(request.signal)
      if (isCurrent(request)) downloadFile(blob, packet ? `preparation-${packet.id}.json` : 'note-preparation.zip')
    } catch {
      if (isCurrent(request)) setFeedback({ text: packet ? '证据下载失败，请重试。' : '下载失败，请重试。', error: true })
    } finally {
      if (downloadRequest.current === request) {
        downloadRequest.current = null
        setDownloading(null)
      }
    }
  }

  const selected = data.packets.find(packet => packet.id === selectedId)
  const search = query.toLowerCase()
  const packets = data.packets.filter(packet =>
    (filter === 'all' || packet.decision === filter) &&
    (confidence === 'all' || (packet.confidence === 'uncertain') === (confidence === 'uncertain')) &&
    `${packet.title}\n${packet.intent}\n${packet.research}`.toLowerCase().includes(search),
  )
  const snapshot = data.snapshot
  const pending = data.packets.filter(packet => packet.decision === 'pending').length
  const interested = data.packets.filter(packet => packet.decision === 'interested').length

  return <section className="preparation-page" aria-labelledby="preparation-title">
    <header className="preparation-header">
      <div><h1 id="preparation-title">待办筹备库</h1><p>从笔记与概念图积累研究材料，等有精力时再挑选尝试。旧笔记中的问题可能已经解决，候选现状仍需核对。</p></div>
      <div className="preparation-actions">
        <button type="button" disabled={busy || saving} onClick={() => void refresh()}>{busy ? '刷新中…' : '刷新'}</button>
        <button type="button" disabled={downloading !== null} onClick={() => void download()}>
          {downloading === 'all' ? '正在下载…' : '下载全部数据包'}
        </button>
      </div>
    </header>
    {loadError && <p className="preparation-error" role="alert">{loadError}</p>}
    {feedback && <p className={feedback.error ? 'preparation-error' : 'preparation-success'} role={feedback.error ? 'alert' : 'status'}>{feedback.text}</p>}
    <div className="preparation-summary"><span>{data.packets.length} 份筹备包</span><span>{pending} 待查看</span><span>{interested} 有意尝试</span><span>研究完成也会留在这里等待人工判断</span></div>
    {snapshot && <details className="preparation-coverage">
      <summary>来源快照 · {formatTimestamp(snapshot.created_at)} · {snapshot.coverage.graphs} 张图 / {snapshot.coverage.note_scanned} 条日记</summary>
      <p>已排除 {snapshot.coverage.automatic_excluded} 条已识别的自动导入日记。缺少来源标记的内容保留为“手工或来源待确认”。{snapshot.coverage.note_scan_complete ? '日记扫描已完成。' : '日记只覆盖本次扫描范围，更多历史内容尚待扫描。'}</p>
      {(snapshot.coverage.errors ?? []).map(error => <p key={error.source}>{error.source}：{error.error}</p>)}
    </details>}
    <div className="preparation-workspace">
      <aside aria-label="筹备包列表" aria-busy={busy}>
        <input type="search" aria-label="搜索筹备包" placeholder="搜索意图或研究内容" value={query} onChange={event => setQuery(event.target.value)} />
        <select aria-label="查看标签筛选" value={filter} onChange={event => setFilter(event.target.value)}>
          <option value="all">全部</option>
          {Object.entries(decisionLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
        <select aria-label="意图筛选" value={confidence} onChange={event => setConfidence(event.target.value)}>
          <option value="candidates">明确意图与概念推断</option>
          <option value="uncertain">意图待确认 / 背景概念</option>
          <option value="all">全部材料</option>
        </select>
        {packets.map(packet => <button key={packet.id} type="button" className="preparation-packet"
          aria-pressed={packet.id === selectedId} onClick={() => setSelectedId(packet.id)}>
          <strong>{packet.title}</strong>
          <span>{decisionLabels[packet.decision]} · {confidenceLabels[packet.confidence]}{packet.stale && ' · 原文已变化'}</span>
          <small>{packet.intent.slice(0, 120)}</small>
        </button>)}
        {!busy && !packets.length && <p className="preparation-empty">{data.packets.length ? '没有匹配的筹备包' : '研究材料准备后会出现在这里'}</p>}
      </aside>
      {selected ? <PreparationDetail key={selected.id} packet={selected} reviewDisabled={saving || busy} saving={saving}
        exportDisabled={downloading !== null} exporting={downloading === 'packet'}
        onReview={(decision, note) => void saveReview(selected.id, decision, note)} onExport={() => void download(selected)} />
        : <p className="preparation-empty">{busy ? '正在读取筹备库…' : '选择一份筹备包查看原文与研究'}</p>}
    </div>
    {data.runs.length > 0 && <details className="preparation-coverage">
      <summary>研究运行记录（{data.runs.length}）</summary>
      {data.runs.slice().reverse().map((run, index) => <p key={`${run.recorded_at}-${index}`}>
        {formatTimestamp(run.recorded_at)} · {run.phase} · {run.status} {run.error ?? ''}
      </p>)}
    </details>}
  </section>
}

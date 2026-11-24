import React, { useEffect, useState } from 'react'
import { loadSnapshot, type PreparationPacket, type PreparationSnapshot } from '@/api/notesPreparation'
import { confidenceLabels, decisionLabels, formatTimestamp } from './preparationData'

interface DetailProps {
  packet: PreparationPacket
  reviewDisabled: boolean
  saving: boolean
  exporting: boolean
  exportDisabled: boolean
  onReview: (decision: string, note: string) => void
  onExport: () => void
}

function sourcePath(value: string) {
  if (!value.startsWith('/')) return undefined
  try {
    const url = new URL(value, window.location.origin)
    return url.origin === window.location.origin ? url.href : undefined
  } catch {
    return undefined
  }
}

export function PreparationDetail({ packet, reviewDisabled, saving, exportDisabled, exporting, onReview, onExport }: DetailProps) {
  const evidenceIds = JSON.stringify(packet.evidence_ids)
  const snapshotId = packet.snapshot_id
  const [attempt, setAttempt] = useState(0)
  const revision = JSON.stringify([snapshotId, evidenceIds, attempt])
  const [evidence, setEvidence] = useState<{ revision: string; snapshot: PreparationSnapshot | null } | null>(null)

  useEffect(() => {
    const request = new AbortController()
    void loadSnapshot(snapshotId, JSON.parse(evidenceIds) as string[], request.signal).then(snapshot => {
      if (!request.signal.aborted) setEvidence({ revision, snapshot })
    }, () => {
      if (!request.signal.aborted) setEvidence({ revision, snapshot: null })
    })
    return () => request.abort()
  }, [snapshotId, evidenceIds, revision])

  const current = evidence?.revision === revision ? evidence : null
  return <article className="preparation-detail" aria-labelledby="preparation-packet-title">
    <div className="preparation-heading">
      <h2 id="preparation-packet-title">{packet.title}</h2>
      <button type="button" disabled={!current?.snapshot || exportDisabled} onClick={onExport}>
        {exporting ? '正在下载…' : '下载这份包'}
      </button>
    </div>
    {packet.stale && <p className="preparation-warning">原文已变化。这份研究依据旧快照，尝试前请核对最新笔记。</p>}
    <p className="preparation-intent">{packet.intent}</p>
    <small>{confidenceLabels[packet.confidence]} · {formatTimestamp(packet.created_at)} · {packet.model}</small>
    <h3>研究材料</h3>
    <pre>{packet.research || '已识别候选意图，详细研究尚待补充。'}</pre>
    {packet.dependencies.length > 0 && <><h3>依赖与前提</h3><ul>{packet.dependencies.map(item => <li key={item}>{item}</li>)}</ul></>}
    {packet.questions.length > 0 && <><h3>以后需要你决定</h3><ul>{packet.questions.map(item => <li key={item}>{item}</li>)}</ul></>}
    {packet.references.length > 0 && <><h3>参考资料</h3><ul>{packet.references.map(item => <li key={item}>
      {/^https?:\/\//i.test(item) ? <a href={item} target="_blank" rel="noopener noreferrer">{item}</a> : item}
    </li>)}</ul></>}
    <h3>原文证据</h3>
    {!current ? <p role="status">正在读取原文快照…</p>
      : !current.snapshot && <div><p role="alert">原文快照读取失败。</p>
        <button type="button" onClick={() => setAttempt(previous => previous + 1)}>重试读取快照</button>
      </div>}
    {current?.snapshot?.sources.map(source => {
      const href = sourcePath(source.url)
      return <details key={source.id}>
        <summary>{source.title} · {source.kind === 'pg' ? '概念图' : '手工或来源待确认'}</summary>
        <pre>{source.text}</pre>
        {source.context.length > 0 && <p>邻接概念：{source.context.join(' · ')}</p>}
        {href && <a href={href}>打开来源</a>}
        <small className="preparation-source-id">{source.id} · 版本 {source.revision}</small>
      </details>
    })}
    {packet.history.length > 0 && <details>
      <summary>历史研究版本（{packet.history.length}）</summary>
      {packet.history.map((entry, index) => <div key={`${entry.snapshot_id}-${entry.created_at}-${index}`}>
        <small>{formatTimestamp(entry.created_at)}</small><pre>{entry.research}</pre>
      </div>)}
    </details>}
    <ReviewForm key={JSON.stringify([packet.decision, packet.human_note])} packet={packet} disabled={reviewDisabled} saving={saving} save={onReview} />
  </article>
}

function ReviewForm({ packet, disabled, saving, save }: {
  packet: PreparationPacket
  disabled: boolean
  saving: boolean
  save: DetailProps['onReview']
}) {
  const [decision, setDecision] = useState(packet.decision || 'pending')
  const [note, setNote] = useState(packet.human_note || '')
  return <form className="preparation-review" onSubmit={event => { event.preventDefault(); save(decision, note) }}>
    <h3>留给以后的自己</h3>
    <fieldset disabled={saving}>
      <select aria-label="查看标签" value={decision} onChange={event => setDecision(event.target.value)}>
        {Object.entries(decisionLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </select>
      <textarea aria-label="给自己的备注" rows={3} maxLength={10000} placeholder="可暂时留空，有精力时再看"
        value={note} onChange={event => setNote(event.target.value)} />
      <button type="submit" disabled={disabled}>{saving ? '保存中…' : '保存查看标签'}</button>
    </fieldset>
  </form>
}

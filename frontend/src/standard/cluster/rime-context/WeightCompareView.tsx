import React, { useCallback, useEffect, useRef, useState } from 'react'
import { errorMessage } from '@/api/httpErrors'
import {
  adjustRimeContextWeightCompare, compareRimeContextWeights,
  type RimeContextPredictionSource, type RimeWeightCompareGroup, type RimeWeightCompareItem, type RimeWeightCompareResponse,
} from '@/api/rimeContextPrediction'
import type { AccountSession } from '@/features/account/accountSession'
import { displayContext, indexSourceOptions } from './predictionSources'
import { formatDateTime, formatNumber } from './rimeFormat'
import { useRimeOperation } from './runtimeViews'
import './weightCompareView.css'

export interface WeightCompareDraft {
  source: RimeContextPredictionSource
  text: string
}

function candidatesFor(text: string) {
  return [...new Set(text.split(/[\s,，、;；]+/).filter(Boolean))]
}

function groupText(groups: RimeWeightCompareGroup[], label = (key: string) => key, limit = 3) {
  return groups.slice(0, limit).map(group => `${label(group.key)} ${formatNumber(group.weight)}`).join(' / ') || '-'
}

const weightActions = [
  { direction: -1, label: '降低全局手动权重', symbol: '−' },
  { direction: 1, label: '提高全局手动权重', symbol: '+' },
] as const

export function WeightCompareView({ account, entryId, draft, changeDraft }: {
  account: AccountSession
  entryId: string
  draft: WeightCompareDraft
  changeDraft: (draft: WeightCompareDraft) => void
}) {
  const { operation, run } = useRimeOperation(account, entryId)
  const [result, setResult] = useState<RimeWeightCompareResponse | null>(null)
  const [failure, setFailure] = useState('')
  const [notice, setNotice] = useState<{ error?: boolean; text: string } | null>(null)
  const initialDraft = useRef(draft)

  const compare = useCallback((query: WeightCompareDraft) => {
    const candidates = candidatesFor(query.text)
    setNotice(null)
    setFailure('')
    if (!candidates.length) {
      setResult(null)
      setFailure('请输入要对比的候选词。')
      return
    }
    void run('compare', signal => compareRimeContextWeights(entryId, { candidates, source: query.source, limit: 20 }, signal),
      setResult, error => {
        setResult(null)
        setFailure(errorMessage(error) || '读取候选词权重失败。')
      })
  }, [entryId, run])

  useEffect(() => { compare(initialDraft.current) }, [compare])

  function adjust(item: RimeWeightCompareItem, direction: 1 | -1) {
    const prefix = item.default_pinyin || item.pinyin
    if (!prefix) {
      setNotice({ error: true, text: '这个候选词没有可用拼音，暂时不能调整权重' })
      return
    }
    const baseWeight = Number(item.total_weight || 0)
    if (direction < 0 && baseWeight <= 0) return
    const weight = Math.max(0.1, baseWeight + direction)
    setNotice(null)
    void run(`${direction}:${item.candidate}`, signal => adjustRimeContextWeightCompare(entryId, {
      prefix, candidate: item.candidate, weight, candidates: candidatesFor(draft.text), source: draft.source, limit: 20,
    }, signal), response => {
      setResult(response)
      setNotice({ text: `${item.candidate} 已${direction > 0 ? '升权' : '降权'}到 ${formatNumber(weight)}` })
    }, error => setNotice({ error: true, text: errorMessage(error) || '调整候选词权重失败' }))
  }

  const selectedSource = indexSourceOptions.find(item => item.value === draft.source)
  return <section className="rime-weight-compare" aria-busy={Boolean(operation)}>
    <header className="rime-section-head">
      <div className="rime-section-title">
        <strong>权重对比</strong>
        {result?.rime_dir && <span className="rime-section-path" title={result.rime_dir}>目录 {result.rime_dir}</span>}
      </div>
      <div className="rime-section-actions">
        <select aria-label="索引来源" value={draft.source} title={selectedSource?.title} disabled={Boolean(operation)}
          onChange={event => {
            const option = indexSourceOptions.find(item => item.value === event.currentTarget.value)
            if (!option) return
            const next = { ...draft, source: option.value }
            changeDraft(next)
            compare(next)
          }}>
          {indexSourceOptions.map(item => <option key={item.value} value={item.value} title={item.title}>{item.label}</option>)}
        </select>
        <button type="button" disabled={Boolean(operation) || !candidatesFor(draft.text).length}
          onClick={() => compare(draft)}>对比</button>
      </div>
    </header>
    <section className="rime-weight-input">
      <textarea aria-label="候选词" rows={3} placeholder={'采用\n才用'} value={draft.text} disabled={Boolean(operation)}
        onChange={event => changeDraft({ ...draft, text: event.currentTarget.value })}
        onKeyDown={event => {
          if (event.ctrlKey && event.key === 'Enter') {
            event.preventDefault()
            if (!operation) compare(draft)
          }
        }} />
    </section>
    {notice && <p className="rime-weight-notice" role={notice.error ? 'alert' : 'status'}>{notice.text}</p>}
    {!result?.available ? <section className="rime-unavailable">
      <p role={failure ? 'alert' : undefined}>{failure || result?.message || '输入候选词后查看权重对比。'}</p>
    </section> : <>
      <section className="rime-summary">
        <span><strong>候选词</strong>{formatNumber(result.summary.candidate_count)}</span>
        <span><strong>已命中</strong>{formatNumber(result.summary.matched_count)}</span>
        <span><strong>记录</strong>{formatNumber(result.summary.row_count)}</span>
        {result.updated_at ? <span className="summary-time"><strong>索引更新</strong>{formatDateTime(result.updated_at)}</span> : null}
      </section>
      <div className="rime-weight-table-wrap">
        <table className="rime-weight-table" aria-label="候选词权重对比">
          <thead><tr>
            {['候选词', '总权重', '完整拼音', '记录', '拼音分布', '前文分布', '来源', ''].map(label => <th key={label}>{label}</th>)}
          </tr></thead>
          <tbody>{result.items.map(item => <tr key={item.candidate}>
            <td className="weight-candidate"><strong>{item.candidate}</strong>
              {item.input && item.input !== item.candidate && <small>{item.input}</small>}</td>
            <td>{formatNumber(item.total_weight)}</td>
            <td><span>{item.default_pinyin || '-'}</span>
              {item.exact_prefix_weight ? <small>{formatNumber(item.exact_prefix_weight)}</small> : null}</td>
            <td>{formatNumber(item.row_count)}</td>
            <td title={groupText(item.prefixes, undefined, 20)}>{groupText(item.prefixes)}</td>
            <td title={groupText(item.contexts, displayContext, 20)}>{groupText(item.contexts, displayContext)}</td>
            <td title={groupText(item.comments, undefined, 20)}>{groupText(item.comments)}</td>
            <td className="weight-actions">{weightActions.map(action => <button key={action.direction}
              type="button" aria-label={action.label} title={action.label}
              aria-busy={operation === `${action.direction}:${item.candidate}`}
              disabled={Boolean(operation) || (action.direction < 0 && Number(item.total_weight || 0) <= 0)}
              onClick={() => adjust(item, action.direction)}>{action.symbol}</button>)}</td>
          </tr>)}</tbody>
        </table>
      </div>
    </>}
  </section>
}

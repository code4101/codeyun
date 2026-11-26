import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { errorMessage } from '@/api/httpErrors'
import {
  deleteRimeContextCandidate, fetchRimeContextPredictionTree, refreshRimeContextPredictionTree, updateRimeContextCandidate,
  type RimeContextPredictionRow, type RimeContextPredictionSource, type RimeContextPredictionTree,
} from '@/api/rimeContextPrediction'
import type { AccountSession } from '@/features/account/accountSession'
import { displayContext, indexSourceOptions, isGlobalContext } from './predictionSources'
import { formatDateTime, formatNumber } from './rimeFormat'
import {
  aggregatePrefixGroups, buildContextTailGroups, buildGroupedContexts, buildPrefixSummaryRows, filterContexts,
} from './rimeContextViewModel'
import { useRimeOperation } from './runtimeViews'
import './predictionIndexView.css'

type Scope = 'summary' | 'detail'

export interface PredictionIndexDraft {
  source: RimeContextPredictionSource
  search: string
  contextScope: Scope
  prefixScope: Scope
  tail: string
  context: string
  prefix: string
}

export const initialIndexDraft: PredictionIndexDraft = {
  source: 'snapshot', search: '', contextScope: 'summary', prefixScope: 'detail', tail: '', context: '', prefix: '',
}

const queryFor = (source: RimeContextPredictionSource) => ({ source, limit: 50000 })
const noRows: RimeContextPredictionRow[] = []
const tailLabel = (value: string) => value === '__empty' ? '[空]' : displayContext(value)
const contextTooltip = (value: string) => isGlobalContext(value)
  ? '[起始]：没有前文时只按当前拼音统计候选，作为新起一段的兜底。'
  : `前文片段：${value}`

function fileSize(bytes: number) {
  if (!bytes || bytes < 1024) return `${bytes || 0} B`
  const units = ['KB', 'MB', 'GB']
  const unit = Math.min(units.length - 1, Math.floor(Math.log(bytes) / Math.log(1024)) - 1)
  const size = bytes / 1024 ** (unit + 1)
  return `${size.toFixed(size >= 10 ? 0 : 1)} ${units[unit]}`
}

function ScopeSwitch({ label, value, select }: { label: string; value: Scope; select: (scope: Scope) => void }) {
  return <div className="rime-scope-tabs" role="group" aria-label={label}>
    {(['summary', 'detail'] as const).map(scope => <button key={scope} type="button"
      className={scope === value ? 'is-active' : undefined} aria-pressed={scope === value}
      onClick={() => select(scope)}>{scope === 'summary' ? '汇总' : '明细'}</button>)}
  </div>
}

type CandidateAction = { kind: 'edit' | 'delete'; row: RimeContextPredictionRow }

function CandidateDialog({ action, busy, failure, close, submit }: {
  action: CandidateAction
  busy: boolean
  failure: string
  close: () => void
  submit: (candidate: string, weight: number) => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [candidate, setCandidate] = useState(action.row.candidate)
  const [weight, setWeight] = useState(String(action.row.weight || 1))
  const [validation, setValidation] = useState('')
  const removing = action.kind === 'delete'
  const title = removing ? '删除候选词' : '修改候选词'
  useLayoutEffect(() => {
    const element = dialog.current
    element?.showModal()
    return () => element?.close()
  }, [])
  return <dialog ref={dialog} className="rime-index-dialog" aria-label={title}
    onCancel={event => { event.preventDefault(); if (!busy) close() }}>
    <form noValidate onSubmit={event => {
      event.preventDefault()
      if (busy) return
      if (removing) { submit(candidate, Number(weight)); return }
      if (!candidate.trim()) { setValidation('候选词不能为空'); return }
      if (!Number.isFinite(Number(weight)) || Number(weight) <= 0) { setValidation('权重必须大于 0'); return }
      setValidation('')
      submit(candidate.trim(), Number(weight))
    }}>
      <h2>{title}</h2>
      {removing
        ? <p>确定删除“{displayContext(action.row.context)} / {action.row.prefix} / {action.row.candidate}”这条候选吗？</p>
        : <div className="rime-candidate-fields">
          <div><strong>前文片段</strong>{displayContext(action.row.context)}</div>
          <div><strong>当前拼音</strong>{action.row.prefix}</div>
          <label>候选词<input value={candidate} disabled={busy} placeholder="输入修改后的候选词"
            onChange={event => { setCandidate(event.currentTarget.value); setValidation('') }} /></label>
          <label>权重<input type="number" value={weight} min="0.1" step="1" disabled={busy}
            onChange={event => { setWeight(event.currentTarget.value); setValidation('') }} /></label>
        </div>}
      {(validation || failure) && <p role="alert">{validation || failure}</p>}
      <footer><button type="button" onClick={close} disabled={busy}>取消</button>
        <button type="submit" disabled={busy}>{removing ? '删除' : '保存'}</button></footer>
    </form>
  </dialog>
}

export function PredictionIndexView({ account, entryId, draft, changeDraft }: {
  account: AccountSession; entryId: string; draft: PredictionIndexDraft; changeDraft: (value: PredictionIndexDraft) => void
}) {
  const { operation, run } = useRimeOperation(account, entryId)
  const [tree, setTree] = useState<RimeContextPredictionTree | null>(null)
  const [feedback, setFeedback] = useState<{ error?: boolean; text: string } | null>(null)
  const [candidateAction, setCandidateAction] = useState<CandidateAction | null>(null)
  const [dialogError, setDialogError] = useState('')
  const initialSource = useRef(draft.source)

  const readIndex = useCallback((source: RimeContextPredictionSource, refresh = false) => {
    setFeedback(null)
    const load = refresh ? refreshRimeContextPredictionTree : fetchRimeContextPredictionTree
    void run(refresh ? 'refresh' : 'read', signal => load(entryId, queryFor(source), signal), result => {
      setTree(result)
      if (refresh) setFeedback({ text: result.message || '预测索引已更新' })
    }, error => {
      if (!refresh) setTree(null)
      setFeedback({ error: true, text: errorMessage(error) || (refresh ? '更新预测索引失败' : '读取预测索引失败') })
    })
  }, [entryId, run])
  useEffect(() => { readIndex(initialSource.current) }, [readIndex])

  const rows = tree?.rows ?? noRows
  const grouped = useMemo(() => buildGroupedContexts(rows), [rows])
  const tailGroups = useMemo(() => buildContextTailGroups(filterContexts(grouped, draft.search.trim().toLowerCase(), displayContext)),
    [grouped, draft.search])
  const tail = tailGroups.find(group => group.key === draft.tail) ?? tailGroups[0]
  const context = tail?.contexts.find(group => group.key === draft.context) ?? tail?.contexts[0]
  const prefixes = useMemo(() => draft.contextScope === 'summary'
    ? aggregatePrefixGroups(tail?.contexts ?? [], tail?.key ?? '')
    : context?.prefixes ?? [], [context, draft.contextScope, tail])
  const prefix = prefixes.find(group => group.key === draft.prefix) ?? prefixes[0]
  const shownRows = useMemo(() => draft.prefixScope === 'summary' ? buildPrefixSummaryRows(prefixes) : prefix?.rows ?? noRows,
    [draft.prefixScope, prefix, prefixes])
  const editable = draft.contextScope === 'detail' && draft.prefixScope === 'detail'
  const busy = Boolean(operation)
  const summary = tree?.summary
  useEffect(() => {
    if (!tree?.available) return
    const selection = { tail: tail?.key ?? '', context: context?.key ?? '', prefix: prefix?.key ?? '' }
    if (selection.tail !== draft.tail || selection.context !== draft.context || selection.prefix !== draft.prefix) {
      changeDraft({ ...draft, ...selection })
    }
  }, [changeDraft, context, draft, prefix, tail, tree?.available])

  function openCandidate(kind: CandidateAction['kind'], row: RimeContextPredictionRow) {
    if (!busy) { setDialogError(''); setCandidateAction({ kind, row }) }
  }

  function writeCandidate(candidate: string, weight: number) {
    if (!candidateAction) return
    const { kind, row } = candidateAction
    const key = { context: row.context, prefix: row.prefix, candidate: row.candidate }
    setDialogError('')
    setFeedback(null)
    void run(kind, async signal => {
      if (kind === 'delete') await deleteRimeContextCandidate(entryId, key, signal)
      else await updateRimeContextCandidate(entryId, {
        ...key, original_context: key.context, original_prefix: key.prefix, original_candidate: key.candidate,
        candidate, weight,
      }, signal)
      try {
        return { tree: await fetchRimeContextPredictionTree(entryId, queryFor(draft.source), signal), refreshError: '' }
      } catch (error) {
        return { tree: null, refreshError: errorMessage(error) }
      }
    }, result => {
      setCandidateAction(null)
      setTree(result.tree)
      const text = kind === 'delete' ? '候选词已删除' : '候选词已修改'
      setFeedback(result.refreshError ? { error: true, text: `${text}，重新读取索引失败：${result.refreshError}` } : { text })
    }, error => setDialogError(errorMessage(error)))
  }

  return <div className="rime-prediction-index" aria-busy={busy}>
    <header className="rime-toolbar">
      <label className="rime-field rime-field-index"><span>索引</span>
        <select value={draft.source} disabled={busy} onChange={event => {
          const source = indexSourceOptions.find(item => item.value === event.currentTarget.value)?.value
          if (!source) return
          setTree(null)
          changeDraft({ ...draft, source, tail: '', context: '', prefix: '' })
          readIndex(source)
        }}>{indexSourceOptions.map(item => <option key={item.value} value={item.value} title={item.title}>{item.label}</option>)}</select>
      </label>
      <label className="rime-field rime-field-search"><span>筛选</span>
        <input type="search" value={draft.search} disabled={!rows.length} placeholder="搜索末词 / 前文 / 拼音 / 候选词"
          onChange={event => changeDraft({ ...draft, search: event.currentTarget.value })} />
      </label>
      <div className="rime-actions">
        <button type="button" aria-label="更新预测索引" disabled={busy} onClick={() => readIndex(draft.source, true)}>更新索引</button>
        <details className="rime-index-help"><summary aria-label="小狼毫输入法说明">?</summary>
          <p>这里读取每台设备自己的 Rime 用户目录；完整索引用于分析，全局热索引和前文热索引用于小狼毫快速候选，手动规则用于固定纠偏。</p>
        </details>
      </div>
    </header>
    {feedback && <p className="rime-native-message" role={feedback.error ? 'alert' : 'status'}>{feedback.text}</p>}
    {!tree?.available ? <section className="rime-unavailable">
      <p>{tree?.message || (busy ? '正在读取预测索引…' : '请选择设备查看小狼毫输入法索引。')}</p>
      {tree?.rime_dir && <dl className="rime-meta-list"><dt>Rime目录</dt><dd>{tree.rime_dir}</dd></dl>}
      {!!tree?.files.length && <table className="rime-file-table">
        <thead><tr><th>文件</th><th>状态</th><th>大小</th><th>修改时间</th></tr></thead>
        <tbody>{tree.files.map(file => <tr key={file.key}><td title={file.path || file.key}>{file.key}</td>
          <td>{file.exists ? '存在' : '缺失'}</td><td>{fileSize(file.size)}</td><td>{formatDateTime(file.modified_at)}</td></tr>)}</tbody>
      </table>}
    </section> : <>
      <section className="rime-summary">
        <span><strong>前文片段</strong>{formatNumber(summary?.context_count)}</span>
        <span><strong>当前拼音</strong>{formatNumber(summary?.prefix_count)}</span>
        <span><strong>候选词</strong>{formatNumber(summary?.candidate_count)}</span>
        <span><strong>记录</strong>{formatNumber(summary?.row_count)}</span>
        {tree.rime_dir && <span className="summary-path" title={tree.rime_dir}><strong>目录</strong>{tree.rime_dir}</span>}
      </section>
      <section className="rime-workspace">
        <aside className="rime-context-pane">
          {tailGroups.map(group => <button key={group.key} type="button" className={`context-row${tail?.key === group.key ? ' is-active' : ''}`}
            title={`${tailLabel(group.key)} · ${group.contextCount} 个前文片段`} onClick={() => changeDraft({ ...draft, tail: group.key })}>
            <span className="context-name">{tailLabel(group.key)}</span><span className="context-count">{formatNumber(group.rowCount)}</span>
          </button>)}
          {!tailGroups.length && <div className="rime-pane-empty">没有匹配项</div>}
        </aside>
        <main className="rime-detail-pane">
          {tail && context ? <>
            <header className="rime-detail-head"><span className="detail-label">末词</span><strong>{tailLabel(tail.key)}</strong>
              <span>{formatNumber(tail.contextCount)} 个前文片段</span><span>{formatNumber(tail.rowCount)} 条记录</span>
              <ScopeSwitch label="索引查看方式" value={draft.contextScope} select={value => changeDraft({ ...draft, contextScope: value })} />
            </header>
            {draft.contextScope === 'detail' && <nav className="rime-context-tabs" aria-label="前文片段">
              {tail.contexts.map(group => <button key={group.key} type="button" className={group.key === context.key ? 'is-active' : undefined}
                title={contextTooltip(group.key)} onClick={() => changeDraft({ ...draft, context: group.key })}>
                <span>{displayContext(group.key)}</span><small>{formatNumber(group.rowCount)}</small></button>)}
            </nav>}
            <section className="rime-selected-prefix"><span>{draft.prefixScope === 'summary' ? '候选分布' : '当前拼音'}</span>
              <strong>{draft.prefixScope === 'summary' ? '综合' : prefix?.key || '-'}</strong>
              <small>{formatNumber(shownRows.length)} 个候选词</small>
              <ScopeSwitch label="当前拼音查看方式" value={draft.prefixScope} select={value => changeDraft({ ...draft, prefixScope: value })} />
            </section>
            {draft.prefixScope === 'detail' && <nav className="rime-prefix-tabs" aria-label="当前拼音">
              {prefixes.map(group => <button key={group.key} type="button" className={prefix?.key === group.key ? 'is-active' : undefined}
                title={`当前拼音：${group.key}，权重 ${formatNumber(group.totalWeight)}，候选词 ${formatNumber(group.rows.length)}`}
                onClick={() => changeDraft({ ...draft, prefix: group.key })}><span>{group.key}</span>
                <small>{formatNumber(group.totalWeight)}</small></button>)}
            </nav>}
            <div className="rime-candidate-table-wrap"><table className="rime-candidate-table" aria-label="预测候选词">
              <thead><tr><th>候选词</th><th>权重</th>{editable && <th aria-label="操作" />}</tr></thead>
              <tbody>{shownRows.map((row, position) => <tr key={`${row.context}:${row.prefix}:${row.candidate}:${position}`}
                className={`candidate-row${editable ? '' : ' is-summary'}`}
                title={editable ? `双击修改：${row.prefix} ${row.candidate}` : `汇总候选：${row.candidate}`}
                onDoubleClick={editable ? () => openCandidate('edit', row) : undefined}
                onKeyDown={editable ? event => {
                  if (event.key === 'Enter' && event.target === event.currentTarget) openCandidate('edit', row)
                } : undefined} tabIndex={editable ? 0 : undefined}>
                <td>{row.candidate}</td><td>{formatNumber(row.weight)}</td>
                {editable && <td><button type="button" className="rime-index-delete" aria-label="删除候选词" title="删除候选词"
                  disabled={busy} onDoubleClick={event => event.stopPropagation()} onClick={() => openCandidate('delete', row)}>×</button></td>}
              </tr>)}</tbody>
            </table></div>
          </> : <div className="rime-pane-empty">没有可展示的预测索引。</div>}
        </main>
      </section>
    </>}
    {candidateAction && <CandidateDialog action={candidateAction} busy={busy} failure={dialogError}
      close={() => setCandidateAction(null)} submit={writeCandidate} />}
  </div>
}

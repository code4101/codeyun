import React from 'react'
import type { ReductionDocumentRunRead } from '@/api/reductionDocuments'
import { documentStatus, fileSize } from './ReductionControls'
import type { useReductionModel } from './useReductionModel'
import type { useReductionWorkspace } from './useReductionWorkspace'

type Workspace = ReturnType<typeof useReductionWorkspace>

function Stats({ items, className }: { items: ReadonlyArray<readonly [string, string | number]>; className: string }) {
  return <dl className={className}>{items.map(([name, value]) => <div key={name}>
    <dt className="meta-label">{name}</dt><dd>{value}</dd>
  </div>)}</dl>
}

function RunSummary({ run }: { run: ReductionDocumentRunRead }) {
  const running = run.status === 'running'
  return <div className="run-summary-card">
    <div className="run-summary-head"><strong>最近一次归纳</strong><span>{run.model || run.provider}</span></div>
    {running && <div className="run-progress-card" role="status">
      <div className="run-progress-head"><strong>归纳进度</strong><span>已完成 {run.completed_chunk_count} 次会话</span></div>
      {run.current_level_chunk_count > 0 && <progress aria-label="本层归纳进度" max={run.current_level_chunk_count} value={run.current_level_completed_chunk_count} />}
      <Stats className="run-progress-grid" items={[
        ['原文单元', run.source_unit_count], ['估算层数', run.estimated_level_count || '—'],
        ['当前层', run.current_level_chunk_count ? run.current_level_index + 1 : '—'],
        ['本层进度', `${run.current_level_completed_chunk_count} / ${run.current_level_chunk_count || '—'}`],
      ]} />
    </div>}
    {!running && <Stats className="run-summary-grid" items={[
      ['原文单元', run.source_unit_count], ['层数', run.level_count], ['节点数', run.node_count], ['会话数', run.completed_chunk_count], ['状态', documentStatus(run.status)],
    ]} />}
    {run.top_summary && <p className="run-summary-text">{run.top_summary}</p>}
    {run.error_message && <p className="run-error-text" role="alert">{run.error_message}</p>}
  </div>
}

function Suggestions({ label, questions, select }: { label: string; questions?: string[]; select: (question: string) => void }) {
  if (!questions?.length) return null
  return <div className="suggestion-list"><div className="inspect-title">{label}</div>
    {[...new Set(questions)].map(question => <button key={question} type="button" className="suggestion-item" onClick={() => select(question)}>{question}</button>)}
  </div>
}

export function ReductionResults({ workspace, model }: { workspace: Workspace; model: ReturnType<typeof useReductionModel> }) {
  const { detail, summary, answer, question, operation } = workspace
  const document = detail?.document ?? workspace.selected
  const run = detail?.latest_run
  const activeRun = detail?.active_run
  const text = summary?.result.summary || activeRun?.top_summary || run?.top_summary

  return <section className="result-panel" aria-label="归纳结果">
    <section className="panel-card" aria-label="当前文档">
      <header className="panel-header"><h2>{document ? document.title || document.original_filename : '未选择文档'}</h2>
        {document && <span className={`document-status is-${document.status}`}>{documentStatus(document.status)}</span>}</header>
      {workspace.detailLoading && <p role="status">正在读取文档详情…</p>}
      {workspace.detailError && <p role="alert">{workspace.detailError} <button type="button" onClick={workspace.refreshDetail}>重试详情</button></p>}
      {document && <Stats className="doc-meta-grid" items={[
        ['文件名', document.original_filename], ['大小', fileSize(document.size_bytes)], ['字符数', document.source_char_count], ['归纳次数', document.run_count],
      ]} />}
      {run && <RunSummary run={run} />}
    </section>

    <section className="panel-card" aria-label="全局摘要">
      <header className="panel-header"><h2>全局摘要</h2></header>
      {text ? <div className="summary-block">{summary?.result.topic && <h3>{summary.result.topic}</h3>}<p>{text}</p></div>
        : <p className="placeholder-card">归纳完成后可查看摘要。</p>}
      {!!summary?.result.keywords?.length && <div className="chip-list">{[...new Set(summary.result.keywords)].map(keyword => <span className="chip-item" key={keyword}>{keyword}</span>)}</div>}
      <Suggestions label="可能问题" questions={summary?.result.possible_questions} select={workspace.setQuestion} />
      {summary?.reduction && <Stats className="reduction-meta-grid" items={[
        ['总层数', summary.reduction.level_count], ['总节点', summary.reduction.node_count], ['运行编号', summary.reduction.run_id],
      ]} />}
    </section>

    <section className="panel-card" aria-label="基于索引问答">
      <header className="panel-header"><h2>基于索引问答</h2><button type="button" className="primary-button"
        disabled={!document || !activeRun || !model.connection || !question.trim() || !!operation}
        onClick={() => { if (document && activeRun && model.connection) workspace.ask(document.id, activeRun.id, model.connection) }}>
        {operation?.action === 'query' && operation.documentId === document?.id ? '提问中…' : '提问'}
      </button></header>
      <textarea aria-label="问题" rows={4} value={question} disabled={!activeRun} placeholder="输入关于当前文档的问题" onChange={event => workspace.setQuestion(event.target.value)} />
      {!activeRun && <p className="inline-hint">归纳完成后即可提问。</p>}
      {answer && <div className="query-result">
        <div className="query-answer"><h3>回答</h3><p>{answer.answer}</p></div>
        {answer.summary && <div className="query-summary"><strong>摘要</strong><p>{answer.summary}</p></div>}
        {!!answer.matched_nodes.length && <div className="matched-node-list"><div className="inspect-title">命中节点</div>
          {answer.matched_nodes.map(node => <div className="matched-node-item" key={node.node_id}>
            <div className="matched-node-head"><strong>{node.topic || node.node_id}</strong>{Boolean(node.score) && <span>得分 {node.score}</span>}</div>
            <p>{node.summary}</p>
          </div>)}
        </div>}
        <Suggestions label="继续追问" questions={answer.follow_up_questions} select={workspace.setQuestion} />
      </div>}
    </section>
  </section>
}

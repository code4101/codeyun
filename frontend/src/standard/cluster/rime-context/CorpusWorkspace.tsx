import React, { useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import type { RimeContextArticle } from '@/api/rimeContextPrediction'
import { StandardPagination } from '@/components/StandardPagination'
import type { AccountSession } from '@/features/account/accountSession'
import type { RouteNavigation } from '@/router/reactRoute'
import { articleKind, createCorpusController, isReadonlyArticle, type ArticleSourceType } from './corpusController'
import { formatDateTime, formatNumber } from './rimeFormat'
import './corpusWorkspace.css'

type Controller = ReturnType<typeof createCorpusController>
type Dialog = { kind: 'import'; source: ArticleSourceType } | { kind: 'delete'; article: RimeContextArticle }

function displayName(article: RimeContextArticle) {
  if (article.source_type !== 'device_history' && article.source_type !== 'input_history') return article.title
  const strip = (value: string) => value.replace(/^输入历史\s*[·:：-]\s*/, '').trim()
  return strip(article.source_label || article.title) || strip(article.title) || '本机'
}

function CorpusDialog({ dialog, controller, busy, error, close }: {
  dialog: Dialog; controller: Controller; busy: boolean; error: string; close: () => void
}) {
  const target = useRef<HTMLDialogElement>(null)
  const [title, setTitle] = useState('')
  const [text, setText] = useState('')
  const [weight, setWeight] = useState('8')
  const [enabled, setEnabled] = useState(true)
  const [validation, setValidation] = useState('')
  const removing = dialog.kind === 'delete'
  const phrase = dialog.kind === 'import' && dialog.source !== 'imported_article'
  const label = removing ? `删除${articleKind(dialog.article.source_type)}`
    : phrase ? `导入${articleKind(dialog.source)}` : '导入语料'
  useLayoutEffect(() => {
    const element = target.current
    element?.showModal()
    return () => element?.close()
  }, [])

  return <dialog ref={target} className={`rime-article-dialog${removing ? ' is-confirmation' : ''}`} aria-label={label}
    onCancel={event => { event.preventDefault(); if (!busy) close() }}>
    <form onSubmit={event => {
      event.preventDefault()
      if (busy) return
      if (dialog.kind === 'delete') {
        void controller.remove(dialog.article)?.then(ok => { if (ok) close() })
        return
      }
      if (!text.trim()) {
        setValidation(`${phrase ? articleKind(dialog.source) : '语料内容'}不能为空`)
        return
      }
      setValidation('')
      void controller.importArticle({
        title: title.trim() || (phrase ? articleKind(dialog.source) : undefined),
        content: text, enabled, source_type: dialog.source,
        ...(phrase ? { weight_multiplier: Number(weight) } : {}),
      }).then(ok => { if (ok) close() })
    }}>
      <h2>{label}</h2>
      {removing ? <p>确定删除{articleKind(dialog.article.source_type)}“{dialog.article.title}”吗？</p>
        : <div className="article-dialog-body">
          <label className="article-dialog-field">标题<input placeholder="留空则使用正文第一行" value={title} disabled={busy}
            onChange={event => setTitle(event.currentTarget.value)} /></label>
          <label className="article-dialog-field">{phrase ? '短语' : '正文'}
            <textarea rows={12} value={text} disabled={busy}
              placeholder={phrase ? '每行一个短语；需要指定编码或权重时用 Tab 分隔：候选短语\t编码\t权重' : '粘贴要提炼的语料正文'}
              onChange={event => { setText(event.currentTarget.value); setValidation('') }} />
          </label>
          {phrase && <label className="article-dialog-field">权重<input type="number" min={1} max={100} step={1}
            required disabled={busy} value={weight} onChange={event => setWeight(event.currentTarget.value)} /></label>}
          <label className="article-dialog-check"><input type="checkbox" checked={enabled} disabled={busy}
            onChange={event => setEnabled(event.currentTarget.checked)} />导入后立即参与预测索引</label>
        </div>}
      {(validation || error) && <p role="alert">{validation || error}</p>}
      <footer><button type="button" onClick={close} disabled={busy}>取消</button>
        <button type="submit" disabled={busy}>{removing ? '删除' : label}</button></footer>
    </form>
  </dialog>
}

const saveLabels = { idle: '', dirty: '待保存', saving: '保存中', saved: '已保存', error: '保存失败' } as const

function CorpusPanel({ controller, active }: { controller: Controller; active: boolean }) {
  const state = useSyncExternalStore(controller.subscribe, controller.getSnapshot)
  const [dialog, setDialog] = useState<Dialog | null>(null)
  const articles = state.listing?.articles ?? []
  const current = articles.find(article => article.id === state.articleId)
  const pagination = state.content?.pagination
  const busy = Boolean(state.operation)
  const canImport = state.listing?.available && !busy
  const error = state.feedback?.error ? state.feedback.message : ''
  if (!active) return null

  return <section className="rime-articles" aria-busy={busy}>
    <header className="rime-section-head">
      <div className="rime-section-title"><strong>语料文件清单</strong>
        {state.listing?.rime_dir && <span className="rime-section-path" title={state.listing.rime_dir}>目录 {state.listing.rime_dir}</span>}
      </div>
      <div className="rime-section-actions">
        <button type="button" disabled={!canImport} onClick={() => setDialog({ kind: 'import', source: 'imported_article' })}>
          <span aria-hidden="true">＋ </span>导入语料</button>
        <button type="button" disabled={!canImport} onClick={() => setDialog({ kind: 'import', source: 'lexicon' })}>
          <span aria-hidden="true">＋ </span>导入自定义短语</button>
        <button type="button" disabled={!canImport} onClick={() => void controller.createNegative()}>
          <span aria-hidden="true">＋ </span>新建负向短语</button>
      </div>
    </header>
    {state.feedback && !dialog && <p className="rime-native-message" role={state.feedback.error ? 'alert' : 'status'}>{state.feedback.message}</p>}
    {!state.listing?.available ? <section className="rime-unavailable">
      <p>{state.listing?.message || (busy ? '正在读取语料库…' : '请选择设备查看语料库。')}</p>
      {error && <button type="button" onClick={() => void controller.refresh()} disabled={busy}>重试</button>}
    </section> : articles.length ? <>
      <div className="rime-article-table-scroll">
        <table className="rime-article-table" aria-label="语料文件清单">
          <thead><tr>{['启用', '类型', '名称', '字符', '语料更新', '索引', '索引更新', ''].map(label => <th key={label}>{label}</th>)}</tr></thead>
          <tbody>{articles.map(article => <tr key={article.id}
            className={`article-row${article.id === state.articleId ? ' is-selected' : ''}`}
            tabIndex={busy ? undefined : 0} onClick={() => void controller.select(article.id)}
            onKeyDown={event => { if (event.key === 'Enter' && event.target === event.currentTarget) void controller.select(article.id) }}>
            <td onClick={event => event.stopPropagation()}>
              <button type="button" className="rime-article-toggle" role="switch" aria-checked={article.enabled}
                aria-label={`启用${displayName(article)}`} disabled={busy || isReadonlyArticle(article)}
                onClick={() => void controller.toggle(article, !article.enabled)} />
            </td>
            <td>{articleKind(article.source_type)}</td>
            <td className="article-title" title={[article.title, article.source_label !== article.title && article.source_label,
              article.source_key, article.content_hash?.slice(0, 10)].filter(Boolean).join('\n')}>{displayName(article)}</td>
            <td>{formatNumber(article.char_count)}</td><td>{formatDateTime(article.updated_at)}</td>
            <td>{formatNumber(article.row_count)}</td><td>{formatDateTime(article.processed_at)}</td>
            <td onClick={event => event.stopPropagation()}>{!isReadonlyArticle(article) &&
              <button type="button" className="rime-article-delete" aria-label="删除" title="删除" disabled={busy}
                onClick={() => setDialog({ kind: 'delete', article })}>×</button>}</td>
          </tr>)}</tbody>
        </table>
      </div>
      {current && <article className="rime-history-article rime-article-content" aria-label="语料内容">
        {(pagination || state.saveStatus !== 'idle') && <header className="history-pager">
          {pagination && <>
            <span>每页 {pagination.page_size} 条</span>
            <StandardPagination page={pagination.page} pageSize={pagination.page_size} pageCount={pagination.total_pages}
              total={pagination.total} showPageSize={false} disabled={busy} onPageChange={page => void controller.changePage(page)} />
            <span>{formatNumber(pagination.start_index)}-{formatNumber(pagination.end_index)} / {formatNumber(pagination.total)}</span>
          </>}
          {state.saveStatus !== 'idle' && <span className={`history-save-state is-${state.saveStatus}`}
            role={state.saveStatus === 'error' ? 'alert' : 'status'}>
            {saveLabels[state.saveStatus]}{state.saveError && ` · ${state.saveError}`}
          </span>}
          {state.saveStatus === 'error' && <button type="button" disabled={busy} onClick={() => void controller.flush()}>重试保存</button>}
        </header>}
        {state.readError || (state.content && !state.content.available) ? <section className="rime-unavailable">
          <p role="alert">{state.readError || state.content?.message || '这份语料暂时没有可展示内容。'}</p>
          {state.readError && <button type="button" disabled={busy} onClick={() => void controller.changePage(state.page)}>重试</button>}
        </section> : state.content && (isReadonlyArticle(current) ? <pre>{state.text}</pre>
          : <div className="article-content-editor"><textarea rows={4} aria-label="语料正文" value={state.text} disabled={busy}
            onChange={event => controller.editText(event.currentTarget.value)} /></div>)}
      </article>}
    </> : <div className="rime-pane-empty article-empty">还没有导入语料。</div>}
    {dialog && <CorpusDialog dialog={dialog} controller={controller} busy={busy} error={error || state.saveError}
      close={() => setDialog(null)} />}
  </section>
}

export function CorpusWorkspace({ account, entryId, active, navigation }: {
  account: AccountSession; entryId: string; active: boolean; navigation: RouteNavigation
}) {
  const [controller, setController] = useState<Controller | null>(null)
  useLayoutEffect(() => {
    const current = createCorpusController(account, entryId)
    setController(current)
    return current.dispose
  }, [account, entryId])
  useLayoutEffect(() => { if (active) void controller?.refresh() }, [active, controller])
  useLayoutEffect(() => navigation.beforeLeave?.(() => controller?.flush() ?? true), [controller, navigation])
  return controller && <CorpusPanel controller={controller} active={active} />
}

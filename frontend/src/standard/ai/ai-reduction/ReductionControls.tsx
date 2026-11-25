import React, { useLayoutEffect, useRef, useState } from 'react'
import type { ReductionDocumentRead } from '@/api/reductionDocuments'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import type { useReductionModel } from './useReductionModel'
import type { useReductionWorkspace } from './useReductionWorkspace'

const textFileTypes = '.txt,.md,.markdown,.text,.json,.jsonl,.log,.yaml,.yml,.toml,.csv,.tsv,.py,.rst'

export function documentStatus(status: string) {
  const items: Record<string, string> = { uploaded: '待归纳', indexed: '已归纳', running: '处理中', error: '异常', completed: '已完成', failed: '失败' }
  return items[status] ?? (status || '未知')
}

export function fileSize(size: number) {
  if (!Number.isFinite(size) || size <= 0) return '0 B'
  if (size < 1024) return `${size} B`
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`
  return `${(size / 1024 / 1024).toFixed(1)} MB`
}

export function ReductionControls({ workspace, model }: { workspace: ReturnType<typeof useReductionWorkspace>; model: ReturnType<typeof useReductionModel> }) {
  const input = useRef<HTMLInputElement>(null)
  const [remove, setRemove] = useState<ReductionDocumentRead | null>(null)
  const { selected, detail, operation } = workspace

  return <aside className="control-panel" aria-label="归纳控制">
    <section className="panel-card" aria-label="文本资产">
      <div className="panel-header"><h2>文本资产</h2><div className="panel-header-actions">
        <input ref={input} className="hidden-file-input" aria-label="选择文本文件" type="file" accept={textFileTypes} onChange={event => {
          const file = event.currentTarget.files?.[0]
          event.currentTarget.value = ''
          if (file) workspace.upload(file)
        }} />
        <button type="button" disabled={workspace.loadingDocuments || !!operation} onClick={() => void workspace.reload()}>刷新</button>
        <button type="button" className="primary-button" disabled={!!operation} onClick={() => input.current?.click()}>
          {operation?.action === 'upload' ? '上传中…' : '上传文本'}
        </button>
      </div></div>
      {workspace.loadingDocuments && <p role="status">正在加载文档…</p>}
      {workspace.listError && <p role="alert">{workspace.listError} <button type="button" onClick={() => void workspace.reload()}>重试</button></p>}
      <CatalogViewport className="document-viewport" label="文档列表">
        <div className="document-list">{workspace.documents.map(document => <div key={document.id}
          className={`document-item${document.id === selected?.id ? ' is-active' : ''}`}>
          <button type="button" className="document-select" aria-pressed={document.id === selected?.id} onClick={() => workspace.select(document.id)}>
            <strong>{document.title || document.original_filename}</strong>
            <span className="document-item-meta">{document.original_filename} · {fileSize(document.size_bytes)}</span>
            {document.latest_summary && <span className="document-item-summary">{document.latest_summary}</span>}
          </button>
          <div className="document-item-actions"><span className={`document-status is-${document.status}`}>{documentStatus(document.status)}</span>
            <button type="button" className="document-item-remove" aria-label={`删除 ${document.title || document.original_filename}`}
              disabled={!!operation} onClick={() => setRemove(document)}>删除</button></div>
        </div>)}</div>
        {!workspace.documents.length && !workspace.loadingDocuments && !workspace.listError && <p className="placeholder-card">上传文本后即可开始归纳。</p>}
      </CatalogViewport>
    </section>
    <section className="panel-card" aria-label="模型与动作">
      <div className="panel-header"><h2>模型与动作</h2></div>
      {model.loading && <p role="status">正在读取模型配置…</p>}
      {model.error && <p role="alert">{model.error} <button type="button" onClick={model.retry}>重试模型配置</button></p>}
      <div className="settings-form">
        <label>AI 来源<select value={model.providerId} disabled={!model.data?.providers.length} onChange={event => model.setProvider(event.target.value)}>
          {model.data?.providers.map(provider => <option value={provider.id} key={provider.id}>{provider.label}</option>)}
        </select></label>
        <label>模型<input list="reduction-model-options" value={model.model} disabled={!model.data || !model.providerId} onChange={event => model.setModel(event.target.value)} />
          <datalist id="reduction-model-options">{model.models.map(name => <option key={name} value={name} />)}</datalist></label>
      </div>
      {/(?:^|[-_:])vl(?:$|[-_:])/i.test(model.model.trim()) && <p className="inline-hint warning-hint">当前模型偏向视觉任务，纯文本归纳可能较慢。</p>}
      <div className="action-stack"><button type="button" className="primary-button"
        disabled={!selected || !detail || !model.connection || !!operation || detail.latest_run?.status === 'running'}
        onClick={() => { if (selected && model.connection) workspace.runIndex(selected.id, model.connection) }}>
        {operation?.action === 'index' && operation.documentId === selected?.id ? '归纳中…' : detail?.latest_run ? '重新归纳' : '开始归纳'}
      </button></div>
    </section>
    {remove && <DeleteDialog document={remove} onClose={() => setRemove(null)} onDelete={() => { workspace.remove(remove.id); setRemove(null) }} />}
  </aside>
}

function DeleteDialog({ document, onClose, onDelete }: { document: ReductionDocumentRead; onClose: () => void; onDelete: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  useLayoutEffect(() => {
    const element = dialog.current
    element?.showModal()
    return () => element?.close()
  }, [])
  return <dialog className="reduction-dialog" ref={dialog} aria-label="删除文本资产" onCancel={event => { event.preventDefault(); onClose() }}>
    <h2>删除文本资产</h2><p>{document.title || document.original_filename}</p>
    <p>删除后会同时清理归纳记录、本地附件和检索缓存。</p>
    <div className="panel-header-actions"><button type="button" autoFocus onClick={onClose}>取消</button>
      <button type="button" className="danger-button" onClick={onDelete}>删除</button></div>
  </dialog>
}

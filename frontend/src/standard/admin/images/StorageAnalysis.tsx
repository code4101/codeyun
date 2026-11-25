import React, { useCallback, useState } from 'react'
import {
  fetchStorageAnalysis, previewOptimizedImage, confirmImageOptimization,
  type OptimizeImageRequest, type TopFile,
} from '@/api/admin'
import { useCatalogResource } from '@/components/catalog/useCatalogResource'
import { useCatalogAction } from '@/components/catalog/useCatalogAction'
import { FilesTable, NodesTable } from './ResourceTables'
import { ResourceFeedback, StorageDialog, formatSize } from './storageView'

export default function StorageAnalysis({ revision, onChange }: { revision: number; onChange: () => void }) {
  const read = useCallback((signal: AbortSignal) => fetchStorageAnalysis(signal), [revision])
  const analysis = useCatalogResource(read)
  const [current, setCurrent] = useState<TopFile | null>(null)
  const [notice, setNotice] = useState('')

  return <section className="storage-panel" aria-label="资源分析">
    <div className="storage-heading">
      <h2>资源分析</h2>
      <button type="button" disabled={analysis.loading} onClick={analysis.retry}>刷新数据</button>
    </div>
    <ResourceFeedback resource={analysis} label="资源分析" />
    {notice && <p role="status">{notice}</p>}
    {analysis.data && <div className="storage-columns">
      <section><h3>附件 Top 50 大文件</h3>
        <FilesTable label="附件大文件" rows={analysis.data.top_files} optimize={setCurrent} />
      </section>
      <section><h3>笔记正文 Top 50 大节点</h3>
        <NodesTable rows={analysis.data.top_nodes} />
      </section>
    </div>}
    {current && <OptimizeDialog key={current.filename} file={current} onClose={() => setCurrent(null)}
      onOptimized={() => {
        setCurrent(null)
        setNotice('图片优化成功')
        onChange()
      }} />}
  </section>
}

function OptimizeDialog({ file, onClose, onOptimized }: { file: TopFile; onClose: () => void; onOptimized: () => void }) {
  const [format, setFormat] = useState<OptimizeImageRequest['target_format']>('jpeg')
  const action = useCatalogAction()
  const request = useCallback((): OptimizeImageRequest => ({
    filename: file.filename, target_format: format, quality: 80,
  }), [file.filename, format])
  const read = useCallback((signal: AbortSignal) => previewOptimizedImage(request(), signal), [request])
  const preview = useCatalogResource(read)

  return <StorageDialog title="图片优化预览" onClose={onClose} busy={action.busy}>
    <div className="storage-actions" role="group" aria-label="目标格式">
      {(['jpeg', 'webp'] as const).map(value => <button type="button" key={value} disabled={action.busy}
        aria-pressed={format === value} onClick={() => setFormat(value)}>{value === 'jpeg' ? 'JPEG' : 'WebP'} (80%)</button>)}
    </div>
    <ResourceFeedback resource={preview} label="优化预览" />
    <div className="storage-columns storage-image-comparison">
      <figure><figcaption>原图 · {formatSize(file.size)}</figcaption><img src={file.url} alt="原图" /></figure>
      {preview.data && <figure>
        <figcaption>优化后 · {formatSize(preview.data.optimized_size)} · 省 {formatSize(preview.data.saved_bytes)}</figcaption>
        <img src={preview.data.preview_url} alt="优化后" />
      </figure>}
    </div>
    {action.error && <p role="alert">{action.error}</p>}
    <button type="button" disabled={!preview.data || action.busy}
      onClick={() => void action.run(async signal => {
        const result = await confirmImageOptimization(request(), signal)
        if (!result.success) throw new Error('替换失败')
        if (!signal.aborted) onOptimized()
      })}>{action.busy ? '正在替换' : '确认替换'}</button>
  </StorageDialog>
}

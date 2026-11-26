import React, { useRef, useState } from 'react'
import { FileViewer, useFileViewerState, type FileViewerHandle, type ViewerOptions } from '@file-viewer/react'
import litePreset from '@file-viewer/preset-lite'
import officePreset from '@file-viewer/preset-office'
import archiveRenderer from '@file-viewer/renderer-archive'
import emailRenderer from '@file-viewer/renderer-email'
import styles from './genericFileViewer.module.css'

const options: ViewerOptions = {
  preset: [litePreset, officePreset],
  // The renderer packages require the div provided by FileViewer's DOM surface.
  renderers: [archiveRenderer, emailRenderer] as unknown as ViewerOptions['renderers'],
  rendererMode: 'replace',
  theme: 'light',
  toolbar: { position: 'bottom-right', download: true, print: true, exportHtml: true, zoom: true },
  search: { maxMatches: 1000, caseSensitive: false },
  archive: { cache: true, workerTimeoutMs: 30000 },
  pdf: { toolbar: false, streaming: 'same-origin' },
}

export default function GenericFileViewer({ fileBlob, filename, size }: {
  fileBlob: Blob | null
  filename: string
  size?: number
}) {
  return <div className={styles.viewer}>
    {fileBlob ? <FilePreviewSurface key={JSON.stringify([filename, fileBlob.type, size])}
      file={fileBlob} filename={filename} size={size} />
      : <div className={styles.empty}>选择一个文件后预览</div>}
  </div>
}

function FilePreviewSurface({ file, filename, size }: { file: Blob; filename: string; size?: number }) {
  const viewer = useRef<FileViewerHandle>(null)
  const { state, onStateChange } = useFileViewerState()
  const [error, setError] = useState('')
  const actions = state.availability
  const zoom = state.zoom
  const canZoom = Boolean(zoom?.canZoomIn || zoom?.canZoomOut || zoom?.canReset)
  // The archive renderer can export its visible DOM through core even without an export capability flag.
  const api = viewer.current?.getApi()
  const canExport = actions?.exportHtml || (api && 'getRenderer' in api && api.getRenderer()?.category === 'archive')

  function run(action: (handle: FileViewerHandle) => Promise<unknown>, message: string) {
    if (!viewer.current) return
    setError('')
    void action(viewer.current).catch(() => setError(message))
  }

  return <>
    <FileViewer ref={viewer} file={file} filename={filename} size={size} options={options} onStateChange={onStateChange} />
    {state.ready && actions && (canZoom || actions.download || actions.print || canExport) &&
      <div className={styles.toolbar} role="group" aria-label="文件预览工具">
        {canZoom && <div className={styles.zoom} role="group" aria-label="缩放">
          <button type="button" title="缩小预览" aria-label="缩小预览" disabled={!zoom?.canZoomOut}
            onClick={() => run(handle => handle.zoomOut(), '缩放失败')}><ZoomIcon /></button>
          <button type="button" title="还原比例" aria-label="还原比例" disabled={!zoom?.canReset}
            onClick={() => run(handle => handle.resetZoom(), '缩放失败')}>{zoom?.label ?? '100%'}</button>
          <button type="button" title="放大预览" aria-label="放大预览" disabled={!zoom?.canZoomIn}
            onClick={() => run(handle => handle.zoomIn(), '缩放失败')}><ZoomIcon plus /></button>
        </div>}
        {actions.download && <button type="button" title="下载原始文件" onClick={() => run(handle => handle.downloadOriginalFile(), '下载文件失败')}>下载</button>}
        {actions.print && <button type="button" title="打印完整渲染内容" onClick={() => run(handle => handle.printRenderedHtml(), '打印失败')}>打印</button>}
        {canExport && <button type="button" title="导出当前渲染后的 HTML"
          onClick={() => run(handle => handle.exportRenderedHtml(), '导出 HTML 失败')}>HTML</button>}
      </div>}
    {error && <div className={styles.actionError} role="alert">{error}</div>}
  </>
}

function ZoomIcon({ plus = false }: { plus?: boolean }) {
  return <svg viewBox="0 0 16 16" aria-hidden="true">
    <circle cx="6.8" cy="6.8" r="4.5" /><path d="m10 10 3.3 3.3M4.8 6.8h4" />
    {plus && <path d="M6.8 4.8v4" />}
  </svg>
}

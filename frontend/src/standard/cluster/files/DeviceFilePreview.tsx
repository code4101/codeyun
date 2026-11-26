import React, { useCallback, useId, useLayoutEffect, useRef } from 'react'
import { fetchDeviceFileBlob, type DeviceDirectoryItem } from '@/api/deviceFiles'
import { useCatalogAction } from '@/components/catalog/useCatalogAction'
import { useCatalogResource } from '@/components/catalog/useCatalogResource'
import { resolveCodeyunPreviewKind } from '@/features/files/filePreviewRegistry'
import styles from './deviceFilePreview.module.css'

const loadViewer = () => import('@/features/files/GenericFileViewer')

function LoadingPreview() {
  return <div className={styles.loading} role="status" aria-label="正在加载文件预览">
    <span className={styles.spinner} aria-hidden="true" />
  </div>
}

export function DeviceFilePreview({ entryId, item, close }: {
  entryId: string
  item: DeviceDirectoryItem
  close: () => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const titleId = useId()
  const supported = resolveCodeyunPreviewKind(item.name || item.path) === 'generic'
  const load = useCallback((signal: AbortSignal) => fetchDeviceFileBlob(entryId, { absolute_path: item.path }, signal),
    [entryId, item.path])
  const preview = useCatalogResource(supported ? load : null)
  const viewer = useCatalogResource(supported ? loadViewer : null)
  const GenericFileViewer = viewer.data?.default
  const download = useCatalogAction()
  const error = !supported ? '这个格式暂未接入预览，可先下载或用系统应用打开。'
    : preview.error || viewer.error ? '文件预览加载失败' : ''

  useLayoutEffect(() => {
    const element = dialog.current
    element?.showModal()
    return () => element?.close()
  }, [])

  function downloadFile() {
    void download.run(async signal => {
      let url: string | undefined
      try {
        const blob = await load(signal)
        signal.throwIfAborted()
        url = URL.createObjectURL(blob)
        const link = document.createElement('a')
        link.href = url
        link.download = item.name
        document.body.append(link)
        link.click()
        link.remove()
      } catch {
        throw new Error('下载文件失败')
      } finally {
        if (url) URL.revokeObjectURL(url)
      }
    })
  }

  return <dialog ref={dialog} className={styles.dialog} aria-labelledby={titleId}
    onCancel={event => { event.preventDefault(); close() }} onClick={event => {
      if (event.target !== event.currentTarget) return
      const rect = event.currentTarget.getBoundingClientRect()
      if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) close()
    }}>
    <header className={styles.header}>
      <h2 id={titleId}>{item.name || '文件预览'}</h2>
      <button type="button" className={styles.close} aria-label="关闭此对话框" onClick={close}>
        <svg viewBox="0 0 16 16" aria-hidden="true"><path d="m3 3 10 10M13 3 3 13" /></svg>
      </button>
    </header>
    <div className={styles.body} aria-busy={!error && (preview.loading || viewer.loading)}>
      {error ? <div className={styles.error} role="alert">{error}</div>
        : preview.data && GenericFileViewer
          ? <GenericFileViewer fileBlob={preview.data} filename={item.name} size={item.size ?? preview.data.size} />
          : <LoadingPreview />}
    </div>
    <footer className={styles.footer}>
      {download.error && <span role="alert">{download.error}</span>}
      <button type="button" className={styles.download} disabled={download.busy} onClick={downloadFile}>
        <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 2v8m-3-3 3 3 3-3M3 13h10" /></svg> 下载
      </button>
    </footer>
  </dialog>
}

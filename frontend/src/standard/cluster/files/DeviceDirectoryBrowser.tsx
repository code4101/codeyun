import React, { useEffect, useRef, useState, type RefCallback } from 'react'
import type { DeviceDirectoryItem } from '@/api/deviceFiles'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import { StandardPagination } from '@/components/StandardPagination'
import { formatPreviewKindLabel, resolveCodeyunPreviewKind } from '@/features/files/filePreviewRegistry'
import { formatDate, formatFileSize } from '@/features/media/imageGalleryModel'
import styles from './deviceDirectoryBrowser.module.css'

export interface DeviceDirectoryModel {
  devices: readonly { id: string; device_id: string; name?: string }[]
  entryId: string
  deviceLocked: boolean
  loadingDevices: boolean
  path: string
  pathPlaceholder: string
  fixedRoot: string
  canBrowse: boolean
  canGoUp: boolean
  loading: boolean
  recursive: boolean
  scanLimit: number
  minScanLimit: number
  maxScanLimit: number
  directories: readonly DeviceDirectoryItem[]
  files: readonly DeviceDirectoryItem[]
  previewingPath: string | null
  page: number
  pageSize: number
  chooseDevice: (id: string) => void
  commitPath: (path: string, load: boolean) => void
  goUp: () => void
  changeRecursive: (value: boolean) => void
  changeScanLimit: (value: number | undefined) => void
  openDirectory: (path: string) => void
  previewFile: (item: DeviceDirectoryItem) => void
  changePage: (page: number) => void
}

function FileTable({ files, previewingPath, previewFile }: Pick<DeviceDirectoryModel, 'files' | 'previewingPath' | 'previewFile'>) {
  return <section className={styles.files} aria-label="其他文件">
    <h3>其他文件 <small>{files.length} 项</small></h3>
    <CatalogViewport label="其他文件列表" className={styles.fileViewport}>
      <table>
        <thead><tr><th scope="col">名称</th><th scope="col">类型</th><th scope="col">大小</th>
          <th scope="col">修改时间</th><th scope="col">操作</th></tr></thead>
        <tbody>{files.map(item => <tr key={item.path}>
          <td><span className={styles.fileName} title={item.name}>{item.name}</span></td>
          <td>{formatPreviewKindLabel(resolveCodeyunPreviewKind(item.name || item.path))}</td>
          <td>{typeof item.size === 'number' ? formatFileSize(item.size) : '—'}</td>
          <td>{typeof item.modified_at === 'number' ? formatDate(item.modified_at) : '—'}</td>
          <td><button type="button" className={styles.preview} aria-label={`预览 ${item.name}`}
            disabled={previewingPath === item.path} onClick={() => previewFile(item)}>
            {previewingPath === item.path ? '读取中…' : '预览'}
          </button></td>
        </tr>)}</tbody>
      </table>
    </CatalogViewport>
  </section>
}

export function DeviceDirectoryBrowser({ model, captureConfig, captureDirectory }: {
  model: DeviceDirectoryModel
  captureConfig?: RefCallback<HTMLDivElement>
  captureDirectory?: RefCallback<HTMLDivElement>
}) {
  const [scanDraft, setScanDraft] = useState<string | null>(null)
  const [pathDraft, setPathDraft] = useState<string | null>(null)
  const submit = useRef<HTMLButtonElement>(null)
  const offset = (model.page - 1) * model.pageSize
  useEffect(() => setPathDraft(null), [model.entryId, model.path])

  function commitPath(load: boolean) {
    model.commitPath(pathDraft ?? model.path, load)
    setPathDraft(null)
  }

  return <section className={styles.panel} aria-label="设备目录">
    <div className={styles.config}>
      <label>{model.deviceLocked ? '设备（固定）' : '设备'}
        <select value={model.entryId} disabled={model.loadingDevices || !model.devices.length || model.deviceLocked}
          onChange={event => model.chooseDevice(event.currentTarget.value)}>
          <option value="" disabled>选择设备</option>
          {model.devices.map(item => <option key={item.id} value={item.id}>{item.name || item.device_id}</option>)}
        </select>
      </label>
      <label>预加载上限
        <input type="number" min={model.minScanLimit} max={model.maxScanLimit} step={500}
          value={scanDraft ?? model.scanLimit} onChange={event => setScanDraft(event.currentTarget.value)}
          onBlur={event => {
            if (scanDraft === null) return
            const limit = event.currentTarget.valueAsNumber
            model.changeScanLimit(Number.isFinite(limit) ? limit : undefined)
            setScanDraft(null)
          }} onKeyDown={event => { if (event.key === 'Enter') event.currentTarget.blur() }} />
      </label>
    </div>
    {captureConfig && <div ref={captureConfig} />}
    <form className={styles.toolbar} onSubmit={event => {
      event.preventDefault()
      if (model.canBrowse && !model.loading) commitPath(true)
    }}>
      <input type="search" aria-label="目录路径" value={pathDraft ?? model.path} placeholder={model.pathPlaceholder}
        disabled={!model.entryId} onChange={event => setPathDraft(event.currentTarget.value)}
        onBlur={event => { if (pathDraft !== null && event.relatedTarget !== submit.current) commitPath(false) }} />
      <button ref={submit} type="submit" className={styles.primary} disabled={!model.canBrowse || model.loading}>
        {model.loading ? '正在读取…' : '进入目录'}
      </button>
      <button type="button" disabled={!model.canGoUp || model.loading} onClick={model.goUp}>上一级</button>
      <button type="button" role="switch" aria-label="是否递归检索" aria-checked={model.recursive}
        onClick={() => model.changeRecursive(!model.recursive)}>{model.recursive ? '递归检索' : '当前目录'}</button>
      <span className={styles.count}>{model.directories.length} 项</span>
    </form>
    {model.fixedRoot && <p className={styles.boundary}>当前页面限制在 {model.fixedRoot} 及其子目录。</p>}
    {captureDirectory && <div ref={captureDirectory} />}
    {model.directories.length ? <div className={styles.directories}>
      {model.directories.slice(offset, offset + model.pageSize).map(item => <button type="button" key={item.path}
        className={styles.directory} disabled={model.loading} onClick={() => model.openDirectory(item.path)}>
        <span className={styles.folder} aria-hidden="true" /><span title={item.name}>{item.name}</span>
      </button>)}
    </div> : <p className={styles.empty}>当前目录下没有子目录</p>}
    {model.directories.length > model.pageSize && <div className={styles.pagination}>
      <StandardPagination page={model.page} pageSize={model.pageSize} total={model.directories.length} showPageSize={false}
        disabled={model.loading} onPageChange={model.changePage} />
    </div>}
    {!!model.files.length && <FileTable files={model.files} previewingPath={model.previewingPath} previewFile={model.previewFile} />}
  </section>
}

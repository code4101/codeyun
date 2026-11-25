import React, { useRef, useState } from 'react'
import { StandardPagination } from '@/components/StandardPagination'
import './labelmeBrowser.css'

interface DirectoryControls {
  devices: readonly { id: string; label: string }[]
  entryId: string
  deviceLocked: boolean
  loadingDevices: boolean
  path: string
  pathPlaceholder: string
  fixedRoot: string
  canBrowse: boolean
  canGoUp: boolean
  loadingListing: boolean
  recursive: boolean
  scanLimit: number
  minScanLimit: number
  maxScanLimit: number
  entries: readonly { path: string; name: string }[]
  page: number
  pageSize: number
  onEntryChange: (id: string) => void
  onPathChange: (path: string) => void
  onPathCommit: (load: boolean) => void
  onGoUp: () => void
  onRecursiveChange: (recursive: boolean) => void
  onLimitChange: (limit: number) => void
  onDirectoryOpen: (path: string) => void
  onPageChange: (page: number) => void
}

interface ImageList {
  items: readonly { id: string; name: string }[]
  selectedId: string
  page: number
  pageSize: number
  imageCount: number
  keyword: string
  searchPlaceholder: string
  includeContent: boolean
  loadingContent: boolean
  visitedCount: number
  knownShapeCount: number
  onSearch: (keyword: string) => void
  onIncludeContentChange: (include: boolean) => void
  onItemOpen: (id: string) => void
  onPageChange: (page: number) => void
}

function DirectoryPanel({ directory }: { directory: DirectoryControls }) {
  const [limitDraft, setLimitDraft] = useState<string | null>(null)
  const submit = useRef<HTMLButtonElement>(null)
  const count = directory.entries.length
  const offset = (directory.page - 1) * directory.pageSize
  return <section className="labelme-browser-panel labelme-directory" aria-label="设备目录">
    <div className="labelme-directory-config">
      <label>{directory.deviceLocked ? '设备（固定）' : '设备'}
        <select value={directory.entryId} disabled={directory.loadingDevices || !directory.devices.length || directory.deviceLocked}
          onChange={event => directory.onEntryChange(event.target.value)}>
          <option value="" disabled>选择设备</option>
          {directory.devices.map(device => <option key={device.id} value={device.id}>{device.label}</option>)}
        </select>
      </label>
      <label>加载上限
        <input type="number" min={directory.minScanLimit} max={directory.maxScanLimit} step={500}
          value={limitDraft ?? directory.scanLimit}
          onChange={event => setLimitDraft(event.target.value)}
          onBlur={event => {
            if (limitDraft === null) return
            directory.onLimitChange(event.currentTarget.valueAsNumber)
            setLimitDraft(null)
          }}
          onKeyDown={event => { if (event.key === 'Enter') event.currentTarget.blur() }} />
      </label>
    </div>
    <form className="labelme-directory-toolbar" onSubmit={event => {
      event.preventDefault()
      if (directory.canBrowse && !directory.loadingListing) directory.onPathCommit(true)
    }}>
      <input type="search" className="labelme-directory-path" aria-label="目录路径" value={directory.path}
        placeholder={directory.pathPlaceholder} disabled={!directory.entryId}
        onChange={event => directory.onPathChange(event.target.value)}
        onBlur={event => { if (event.relatedTarget !== submit.current) directory.onPathCommit(false) }} />
      <button ref={submit} type="submit" className="labelme-browse-submit"
        disabled={!directory.canBrowse || directory.loadingListing}>
        {directory.loadingListing ? '正在读取目录…' : '进入目录'}
      </button>
      <button type="button" disabled={!directory.canGoUp || directory.loadingListing} onClick={directory.onGoUp}>上一级</button>
      <button type="button" role="switch" aria-label="是否递归检索" aria-checked={directory.recursive}
        onClick={() => directory.onRecursiveChange(!directory.recursive)}>
        {directory.recursive ? '递归检索' : '当前目录'}
      </button>
      <span className="labelme-count">{count} 项</span>
    </form>
    {directory.fixedRoot && <p className="labelme-directory-boundary">当前页面限制在 {directory.fixedRoot} 及其子目录。</p>}
    {count ? <div className="labelme-browser-grid">
      {directory.entries.slice(offset, offset + directory.pageSize).map(entry => <button type="button" key={entry.path}
        className="labelme-directory-entry" onClick={() => directory.onDirectoryOpen(entry.path)}>
        <span className="labelme-folder-icon" aria-hidden="true" />
        <span title={entry.name}>{entry.name}</span>
      </button>)}
    </div> : <p className="labelme-directory-empty">当前目录下没有子目录</p>}
    {count > directory.pageSize && <div className="labelme-browser-pagination">
      <StandardPagination page={directory.page} pageSize={directory.pageSize} total={count}
        showPageSize={false} onPageChange={directory.onPageChange} />
    </div>}
  </section>
}

export function LabelmeBrowser({ directory, images }: { directory: DirectoryControls; images: ImageList }) {
  const filteredCount = images.items.length
  const offset = (images.page - 1) * images.pageSize
  return <div className="labelme-browser">
    <div className="labelme-browser-top">
      <aside className="labelme-browser-panel" aria-label="标注概览">
        <div className="labelme-browser-heading">
          <h3>标注概览</h3>
          <span className="labelme-count">{filteredCount} / {images.imageCount}</span>
        </div>
        <div className="labelme-overview-stats">
          <div><span>当前目录图片</span><strong>{images.imageCount}</strong></div>
          <div><span>已读取 / 已知标注数</span><strong>{images.visitedCount} / {images.knownShapeCount}</strong>
            <small>只统计已打开过的标注文件</small></div>
        </div>
        <div className="labelme-search">
          <label>搜索
            <input type="search" value={images.keyword} placeholder={images.searchPlaceholder}
              onChange={event => images.onSearch(event.target.value)} />
          </label>
          <label className="labelme-search-option">
            <input type="checkbox" checked={images.includeContent}
              onChange={event => images.onIncludeContentChange(event.target.checked)} />包含标注正文
          </label>
          {images.loadingContent && <span className="labelme-count" role="status">读取中</span>}
        </div>
      </aside>
      <DirectoryPanel key={directory.entryId} directory={directory} />
    </div>
    <section className="labelme-browser-panel" aria-label="图片列表">
      <h3>图片列表</h3>
      {filteredCount ? <div className="labelme-browser-grid">
        {images.items.slice(offset, offset + images.pageSize).map((item, index) => <button type="button" key={item.id} className="labelme-image-entry"
          aria-pressed={item.id === images.selectedId} onClick={() => images.onItemOpen(item.id)}>
          <span className="labelme-image-index" aria-hidden="true">{offset + index + 1}</span>
          <span title={item.name}>{item.name}</span>
        </button>)}
      </div> : <p className="labelme-empty">{images.imageCount ? '当前筛选没有文件' : '当前目录下没有可标注图片'}</p>}
      {filteredCount > images.pageSize && <div className="labelme-browser-pagination">
        <StandardPagination page={images.page} pageSize={images.pageSize} total={filteredCount}
          showPageSize={false} onPageChange={images.onPageChange} />
      </div>}
    </section>
  </div>
}

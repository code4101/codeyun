import React, { lazy, Suspense, useId, useRef, type ReactNode } from 'react'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import { formatFileSize, normalizeGallerySortProgram, type FolderOption, type GallerySortProgram,
  type GalleryViewMode } from '@/features/media/imageGalleryModel'
import styles from './imageGallerySidebar.module.css'

const GallerySortProgramBar = lazy(() => import('./GallerySortProgramBar').then(module => ({ default: module.GallerySortProgramBar })))

export interface ImageGallerySidebarData {
  sourceLabel?: string
  sourceTag?: string
  sourceTagType?: '' | 'primary' | 'success' | 'warning' | 'info' | 'danger'
  showVisibleCountStat?: boolean
  visibleCount: number
  loadedCount: number
  itemCountLabel?: string
  totalBytes: number
  summaryTotalBytes?: number | null
  keyword: string
  showSortProgram?: boolean
  sortProgram: GallerySortProgram
  sortSummaryLabel?: string
  showThumbnailScaleControl?: boolean
  thumbnailScale: number
  showViewModeControl?: boolean
  viewMode: GalleryViewMode
  showFolderFilter?: boolean
  currentFolderLabel?: string
  allItemsLabel?: string
  imagesLength: number
  folderFilter: string
  allFoldersKey: string
  folderOptions: readonly FolderOption[]
}

interface SidebarProps extends ImageGallerySidebarData {
  extra?: ReactNode
  onKeyword: (value: string) => void
  onSortProgram: (value: GallerySortProgram) => void
  onThumbnailScale: (value: number) => void
  onViewMode: (value: GalleryViewMode) => void
  onFolderFilter: (value: string) => void
}

const modes = [['masonry', '瀑布流'], ['grid', '卡片']] as const
const MIN_SCALE = 10
const MAX_SCALE = 100

export function ImageGallerySidebarPanel({
  sourceLabel, sourceTag, sourceTagType = 'primary', showVisibleCountStat = true, visibleCount, loadedCount,
  itemCountLabel = '张图片', totalBytes, summaryTotalBytes, keyword, showSortProgram = true, sortProgram,
  sortSummaryLabel, showThumbnailScaleControl = true, thumbnailScale, showViewModeControl = true,
  viewMode, showFolderFilter = true, currentFolderLabel, allItemsLabel = '全部图片', imagesLength,
  folderFilter, allFoldersKey, folderOptions, extra, onKeyword, onSortProgram, onThumbnailScale, onViewMode, onFolderFilter,
}: SidebarProps) {
  const search = useRef<HTMLInputElement>(null)
  const searchId = useId()
  const summaryBytes = typeof summaryTotalBytes === 'number' && Number.isFinite(summaryTotalBytes) && summaryTotalBytes >= 0
    ? summaryTotalBytes : totalBytes
  const folders = [{ key: allFoldersKey, label: allItemsLabel, fullPath: '显示整个目录树', depth: 0, count: imagesLength }, ...folderOptions]

  return <div className={styles.sidebarContent} data-gallery-sidebar>
    {(sourceLabel || sourceTag) && <header className={styles.sidebarHeader}>
      <div><div className={styles.sectionLabel}>当前来源</div><h2>{sourceLabel}</h2></div>
      {sourceTag && <span className={styles.sourceTag} data-tone={sourceTagType}>{sourceTag}</span>}
    </header>}

    <div className={styles.statsGrid}>
      {showVisibleCountStat && <div className={styles.statCard}>
        <span className={styles.statLabel}>当前可见 / 已加载</span>
        <strong>{visibleCount} / {loadedCount}</strong>
        <small>{itemCountLabel}</small>
      </div>}
      <div className={`${styles.statCard}${showVisibleCountStat ? '' : ` ${styles.statCardWide}`}`}>
        <span className={styles.statLabel}>当页体积 / 总体积</span>
        <strong className={styles.statValueCompact}>{formatFileSize(totalBytes)} / {formatFileSize(summaryBytes)}</strong>
      </div>
    </div>

    {extra && <div className={styles.controlGroup}>{extra}</div>}

    <div className={styles.controlGroup}>
      <label className={styles.sectionLabel} htmlFor={searchId}>搜索</label>
      <div className={styles.searchField}>
        <input id={searchId} ref={search} value={keyword} onChange={event => onKeyword(event.currentTarget.value)}
          placeholder="按文件名或相对路径筛选" />
        {keyword && <button type="button" className={styles.clearSearch} aria-label="清空搜索" onClick={() => {
          onKeyword('')
          search.current?.focus()
        }}><svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="6" /><path d="m6 6 4 4m0-4-4 4" /></svg></button>}
      </div>
    </div>

    {showSortProgram && <div className={styles.controlGroup}>
      <Suspense fallback={null}><GallerySortProgramBar modelValue={sortProgram} caption={sortSummaryLabel}
        helpText="像星图笔记一样按规则链配置。" onChange={value => onSortProgram(normalizeGallerySortProgram(value as GallerySortProgram))} /></Suspense>
    </div>}

    {showThumbnailScaleControl && <div className={styles.controlGroup}>
      <div className={styles.sectionRow}>
        <span className={styles.sectionLabel}>缩放比例</span><span className={styles.sectionValue}>{thumbnailScale}%</span>
      </div>
      <input type="range" className={styles.scale} aria-label="缩放比例" min={MIN_SCALE} max={MAX_SCALE} step={5}
        value={thumbnailScale} onChange={event => onThumbnailScale(event.currentTarget.valueAsNumber)}
        style={{ '--filled': `${(thumbnailScale - MIN_SCALE) / (MAX_SCALE - MIN_SCALE) * 100}%` } as React.CSSProperties} />
    </div>}

    {showViewModeControl && <div className={styles.controlGroup}>
      <div className={styles.sectionRow}><span className={styles.sectionLabel}>浏览模式</span></div>
      <div className={styles.viewModeSwitch} role="group" aria-label="浏览模式">
        {modes.map(([mode, label]) => <button key={mode} type="button" aria-pressed={viewMode === mode}
          onClick={() => onViewMode(mode)}>{label}</button>)}
      </div>
    </div>}

    {showFolderFilter && <div className={`${styles.controlGroup} ${styles.foldersGroup}`}>
      <div className={styles.sectionRow}>
        <span className={styles.sectionLabel}>文件夹</span><span className={styles.sectionValue}>{currentFolderLabel}</span>
      </div>
      <CatalogViewport label="文件夹" className={styles.folderList}>
        <div className={styles.folderItems}>
          {folders.map(folder => <button type="button" key={folder.key} className={styles.folderItem}
            aria-pressed={folderFilter === folder.key} onClick={() => onFolderFilter(folder.key)}>
            <span className={styles.folderText} style={{ paddingLeft: folder.depth * 16 }}>
              <span className={styles.folderName}>{folder.label}</span>
              <span className={styles.folderPath}>{folder.fullPath}</span>
            </span>
            <span className={styles.folderCount}>{folder.count}</span>
          </button>)}
        </div>
      </CatalogViewport>
    </div>}
  </div>
}

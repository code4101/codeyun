import React, { type Dispatch, type SetStateAction } from 'react'
import { ALL_FOLDERS, formatFileSize, type FolderOption } from '@/features/media/imageGalleryModel'
import { GallerySortControls } from './GallerySortControls'
import type { GalleryPreferences } from './galleryPreferences'
import styles from './imageBrowser.module.css'

interface Props {
  sourceLabel: string
  loaded: number
  visible: number
  loadedBytes: number
  visibleBytes: number
  keyword: string
  folder: string
  folders: FolderOption[]
  preferences: GalleryPreferences
  onPreferences: Dispatch<SetStateAction<GalleryPreferences>>
  onKeyword: (keyword: string) => void
  onFolder: (folder: string) => void
}

export function GallerySidebar(props: Props) {
  const { preferences, onPreferences } = props
  return <aside className={styles.sidebar} aria-label="文件筛选">
    <header>
      <span className={styles.eyebrow}>当前来源</span>
      <h2>{props.sourceLabel}</h2>
    </header>
    <div className={styles.stats}>
      <p>当前可见 / 已加载 <strong>{props.visible} / {props.loaded}</strong></p>
      <p>当前体积 / 总体积 <strong>{formatFileSize(props.visibleBytes)} / {formatFileSize(props.loadedBytes)}</strong></p>
    </div>
    <label className={styles.filterGroup}>
      搜索
      <input type="search" value={props.keyword} placeholder="按文件名或相对路径筛选"
        onChange={event => props.onKeyword(event.target.value)} />
    </label>
    <GallerySortControls program={preferences.sortProgram}
      onChange={sortProgram => onPreferences(current => ({ ...current, sortProgram }))} />
    <label className={styles.filterGroup}>
      缩放比例 {preferences.thumbnailScale}%
      <input type="range" aria-label="缩放比例" min={10} max={100} step={5} value={preferences.thumbnailScale}
        onChange={event => {
          const thumbnailScale = Number(event.target.value)
          onPreferences(current => ({ ...current, thumbnailScale }))
        }} />
    </label>
    <div className={styles.filterGroup}>
      <h3>浏览模式</h3>
      <div className={styles.actions}>
        {(['masonry', 'grid'] as const).map(viewMode => <button key={viewMode} type="button"
          aria-pressed={preferences.viewMode === viewMode}
          onClick={() => onPreferences(current => ({ ...current, viewMode }))}>
          {viewMode === 'masonry' ? '瀑布流' : '卡片'}
        </button>)}
      </div>
    </div>
    <nav className={styles.filterGroup} aria-label="文件夹">
      <h3>文件夹</h3>
      <div className={styles.folders}>
        <button type="button" aria-pressed={props.folder === ALL_FOLDERS} onClick={() => props.onFolder(ALL_FOLDERS)}>
          全部文件 <span>{props.loaded}</span>
        </button>
        {props.folders.map(folder => <button key={folder.key} type="button"
          aria-pressed={props.folder === folder.key} title={folder.fullPath} style={{ paddingInlineStart: 10 + folder.depth * 12 }}
          onClick={() => props.onFolder(folder.key)}>
          {folder.label} <span>{folder.count}</span>
        </button>)}
      </div>
    </nav>
  </aside>
}

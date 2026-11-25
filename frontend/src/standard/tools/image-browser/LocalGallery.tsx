import React, { useMemo, useRef, useState, type Dispatch, type SetStateAction } from 'react'
import {
  ALL_FOLDERS, DEFAULT_THUMBNAIL_REFERENCE_WIDTH, buildGalleryFolderOptions, isImageInFolder, sortGalleryImages,
} from '@/features/media/imageGalleryModel'
import { GallerySidebar } from './GallerySidebar'
import { GalleryTiles } from './GalleryTiles'
import { ConfirmMediaDeletion, MediaPreview, type ReadMetadata } from './MediaPreview'
import type { GalleryPreferences } from './galleryPreferences'
import type { LocalMedia } from './localMedia'
import styles from './imageBrowser.module.css'

interface Props {
  items: LocalMedia[]
  sourceLabel: string
  sourceRevision: number
  preferences: GalleryPreferences
  onPreferences: Dispatch<SetStateAction<GalleryPreferences>>
  onDelete: (media: LocalMedia) => Promise<{ error: string }>
  onMetadata: ReadMetadata
}

export function LocalGallery({ items, sourceLabel, sourceRevision, preferences, onPreferences, onDelete, onMetadata }: Props) {
  const [keyword, setKeyword] = useState('')
  const [folder, setFolder] = useState(ALL_FOLDERS)
  const [previewId, setPreviewId] = useState<string | null>(null)
  const [deleteRequested, setDeleteRequested] = useState<LocalMedia | null>(null)
  const [deleteError, setDeleteError] = useState('')
  const gallery = useRef<HTMLElement>(null)
  const folders = useMemo(() => buildGalleryFolderOptions(items), [items])
  const currentFolder = folders.some(option => option.key === folder) ? folder : ALL_FOLDERS
  const query = keyword.trim().toLowerCase()

  const visible = useMemo(() => {
    const matching = items.filter(media =>
      (currentFolder === ALL_FOLDERS || isImageInFolder(media.folderPath, currentFolder))
      && (!query || `${media.name} ${media.relativePath}`.toLowerCase().includes(query)))
    return sortGalleryImages(matching, preferences.sortProgram)
  }, [items, currentFolder, query, preferences.sortProgram])
  const previewIndex = visible.findIndex(media => media.id === previewId)
  const preview = visible[previewIndex]
  const thumbnailWidth = Math.max(48, Math.round(DEFAULT_THUMBNAIL_REFERENCE_WIDTH * preferences.thumbnailScale / 100))

  function closePreview(id: string | null = previewId) {
    setPreviewId(null)
    setDeleteError('')
    requestAnimationFrame(() => {
      const item = id && gallery.current?.querySelector<HTMLButtonElement>(`[data-media-id="${CSS.escape(id)}"]`)
      if (item) item.focus({ preventScroll: true })
      else gallery.current?.querySelector<HTMLElement>('[tabindex="-1"]')?.focus({ preventScroll: true })
    })
  }

  async function confirmDeletion() {
    if (!deleteRequested) return
    const nextId = visible[previewIndex + 1]?.id ?? visible[previewIndex - 1]?.id
    const { error } = await onDelete(deleteRequested)
    setDeleteRequested(null)
    setDeleteError(error)
    if (error) return
    if (nextId) setPreviewId(nextId)
    else closePreview(null)
  }

  if (!items.length) return <section className={styles.empty}>
    <h2>还没有加载文件</h2>
    <p>选择目录后，可按文件夹或关键字筛选，点击缩略图预览。</p>
  </section>

  return <section className={`${styles.workspace} ${preferences.showSidebar ? '' : styles.collapsed}`}>
    {preferences.showSidebar && <GallerySidebar sourceLabel={sourceLabel}
      loaded={items.length} visible={visible.length}
      loadedBytes={items.reduce((sum, media) => sum + media.size, 0)}
      visibleBytes={visible.reduce((sum, media) => sum + media.size, 0)}
      keyword={keyword} folder={currentFolder} folders={folders} preferences={preferences}
      onPreferences={onPreferences} onKeyword={setKeyword} onFolder={setFolder} />}
    <main className={styles.gallery} ref={gallery}>
      <header><h2>{visible.length} 个文件</h2>
        <p>目录筛：{currentFolder === ALL_FOLDERS ? '全部文件'
          : folders.find(option => option.key === currentFolder)?.fullPath}
          {keyword && ` · 搜索：${keyword}`}</p>
      </header>
      {visible.length
        ? <GalleryTiles key={JSON.stringify([sourceRevision, currentFolder, query, preferences.viewMode])}
            items={visible} mode={preferences.viewMode} thumbnailWidth={thumbnailWidth}
            onMetadata={onMetadata} onOpen={setPreviewId} />
        : <p className={styles.noResults}>当前筛选条件下没有可显示的文件</p>}
    </main>
    {preview && <MediaPreview media={preview} count={visible.length} position={previewIndex}
      confirming={Boolean(deleteRequested)} deleteError={deleteError}
      onMove={direction => setPreviewId(visible[previewIndex + direction]?.id ?? preview.id)}
      onClose={() => closePreview()}
      onDelete={() => { setDeleteError(''); setDeleteRequested(preview) }} onMetadata={onMetadata} />}
    {deleteRequested && <ConfirmMediaDeletion media={deleteRequested}
      onCancel={() => setDeleteRequested(null)} onConfirm={confirmDeletion} />}
  </section>
}

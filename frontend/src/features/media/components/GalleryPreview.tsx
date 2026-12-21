import React, { useCallback, useLayoutEffect, useRef, useState } from 'react'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import { formatDate, formatFileSize, formatResolution, type GalleryItem } from '@/features/media/imageGalleryModel'
import { GalleryOriginalImage } from './GalleryOriginalImage'
import styles from './galleryPreview.module.css'

export interface GalleryPreviewModel {
  image: GalleryItem
  kind: 'image' | 'video' | 'pdf'
  videoSource: string
  canPlayClip: boolean
  clipLabel: string
  clipStatus: string
  clipError: boolean
  previous: boolean
  next: boolean
  position: string
  folder: string
  format: string
  duration: string
  placeholder: string
  weight?: number
  weightBusy: boolean
  cover?: { label: string; busy: boolean }
  local?: { label: string; busy: boolean }
  reader?: { label: string; busy: boolean }
  copy?: { label: string; busy: boolean }
  delete?: { label: string; busy: boolean }
  reveal?: { label: string; busy: boolean }
}

export interface GalleryPreviewActions {
  playClip: () => void
  previous: () => void
  next: () => void
  setCover: () => void
  openLocal: (image: GalleryItem) => void
  read: (image: GalleryItem) => void
  copy: () => void
  remove: (id: string) => void
  reveal: () => void
  adjustWeight: (id: string, direction: 1 | -1) => void
  close: () => void
  imageLoaded: (id: string, event: Event) => void
  attachVideo: (element: HTMLVideoElement | null, previous: HTMLVideoElement | null) => void
  videoWeightKey: (direction: 1 | -1, event: KeyboardEvent) => void
  videoMetadata: (id: string, event: Event) => void
  videoTime: () => void
  videoSeeking: () => void
  videoWaiting: () => void
  videoCanPlay: () => void
  videoPlaying: () => void
  videoError: () => void
}

function Command({ label, action, tone = 'normal', busy, disabled }: {
  label: string; action: () => void; tone?: 'normal' | 'primary' | 'danger'; busy?: boolean; disabled?: boolean
}) {
  return <button type="button" className={styles.command} data-tone={tone} disabled={disabled || busy}
    aria-busy={busy || undefined} onClick={action}>{busy && <span className={styles.spinner} aria-hidden="true" />}{label}</button>
}

export function GalleryPreview({ model, actions }: {
  model: GalleryPreviewModel; actions: GalleryPreviewActions
}) {
  const { image, kind } = model
  const dialog = useRef<HTMLDialogElement>(null)
  const closeButton = useRef<HTMLButtonElement>(null)
  const video = useRef<HTMLVideoElement | null>(null)
  const imageButton = useRef<HTMLButtonElement>(null)
  const [originalId, setOriginalId] = useState<string | null>(null)
  const { attachVideo } = actions
  const bindVideo = useCallback((element: HTMLVideoElement | null) => {
    attachVideo(element, video.current)
    video.current = element
  }, [attachVideo])
  useLayoutEffect(() => {
    const element = dialog.current
    element?.showModal()
    closeButton.current?.focus({ preventScroll: true })
    return () => element?.close()
  }, [])
  const meta = [
    ['文件夹', model.folder], ['文件名', image.name], ['格式', model.format],
    ...(model.duration ? [['时长', model.duration]] : []),
    ...(model.clipLabel ? [['片段', model.clipLabel]] : []),
    ['分辨率', formatResolution(image)], ['大小', formatFileSize(image.size)],
    ...(image.createdAt !== undefined ? [['创建时间', image.createdAt === null ? '--' : formatDate(image.createdAt)]] : []),
    ['修改时间', formatDate(image.modifiedAt)],
  ]

  return <dialog ref={dialog} className={`preview-dialog ${styles.previewDialog}${kind === 'pdf' ? ` ${styles.pdfDialog}` : ''}`}
    data-gallery-preview-dialog aria-label={`预览 · ${image.name}`} onCancel={event => {
      event.preventDefault()
      if (event.target === event.currentTarget) actions.close()
    }} onClick={event => {
      if (event.target !== event.currentTarget) return
      const rect = event.currentTarget.getBoundingClientRect()
      if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) actions.close()
    }}>
    <header className={styles.frameHeader}>
    <div className={styles.previewHeader} data-react-gallery-preview-controls>
      <div className={styles.previewActions}>
        {model.canPlayClip && <Command label="播放片段" tone="primary" action={actions.playClip} />}
        <Command label="上一张" disabled={!model.previous} action={actions.previous} />
        <Command label="下一张" tone="primary" disabled={!model.next} action={actions.next} />
        {model.cover && <Command {...model.cover} action={actions.setCover} />}
        {model.local && <Command {...model.local} action={() => actions.openLocal(image)} />}
        {model.weight !== undefined && <div className={styles.previewWeightControl} aria-label="调整当前文件权重">
          <button type="button" className={styles.previewWeightButton} disabled={model.weightBusy}
            aria-label="权重减一" onClick={() => actions.adjustWeight(image.id, -1)}>
            <svg viewBox="0 0 16 16" aria-hidden="true"><path d="m10 3-5 5 5 5" /></svg>
          </button>
          <span className={styles.previewWeightValue}>{model.weight}</span>
          <button type="button" className={styles.previewWeightButton} disabled={model.weightBusy}
            aria-label="权重加一" onClick={() => actions.adjustWeight(image.id, 1)}>
            <svg viewBox="0 0 16 16" aria-hidden="true"><path d="m6 3 5 5-5 5" /></svg>
          </button>
        </div>}
        {model.reader && <Command {...model.reader} action={() => actions.read(image)} />}
        {model.copy && <Command {...model.copy} action={actions.copy} />}
      </div>
      <div className={styles.previewHeaderSide}>
        <span className={styles.position}>{model.position}</span>
        {model.delete && <Command {...model.delete} tone="danger" action={() => actions.remove(image.id)} />}
      </div>
    </div>
    <button type="button" ref={closeButton} className={styles.close} aria-label="关闭预览" onClick={actions.close}>
      <svg viewBox="0 0 16 16" aria-hidden="true"><path d="m3 3 10 10M13 3 3 13" /></svg>
    </button>
    </header>
    <div className={styles.previewBody}>
    <div className={`${styles.previewLayout}${kind === 'pdf' ? ` ${styles.pdfLayout}` : ''}`} data-react-gallery-preview>
      <div className={styles.previewStage}>
        {!image.url ? <div className={styles.previewPlaceholder}>{model.placeholder}</div>
          : kind === 'video' ? <video ref={bindVideo} className={styles.previewVideo} src={model.videoSource}
              controls playsInline preload="metadata" onKeyDownCapture={event => {
                if (event.key === 'ArrowUp' || event.key === 'ArrowDown') actions.videoWeightKey(event.key === 'ArrowUp' ? 1 : -1, event.nativeEvent)
              }} onLoadedMetadata={event => actions.videoMetadata(image.id, event.nativeEvent)} onTimeUpdate={actions.videoTime}
              onSeeking={actions.videoSeeking} onWaiting={actions.videoWaiting} onCanPlay={actions.videoCanPlay}
              onPlaying={actions.videoPlaying} onError={actions.videoError} />
          : kind === 'pdf' ? <iframe className={styles.previewPdf} src={image.url} title={image.name} />
          : <button type="button" ref={imageButton} className={styles.previewImage} aria-label="点击放大查看原图"
              title="点击放大查看原图" onClick={() => setOriginalId(image.id)}>
              <img src={image.url} alt={image.name} onLoad={event => actions.imageLoaded(image.id, event.nativeEvent)} />
            </button>}
        {model.clipStatus && <div className={`${styles.previewClipStatus}${model.clipError ? ` ${styles.isError}` : ''}`}>
          {model.clipStatus}
        </div>}
      </div>
      <CatalogViewport label="文件信息" className={styles.previewSidebar}>
        <div className={styles.metaCard}>
          {meta.map(([label, value]) => <div className={styles.metaRow} key={label}>
            <span className={styles.metaLabel}>{label}</span><span className={styles.metaValue}>{value}</span>
          </div>)}
          {model.reveal && <div className={styles.metaActions}><Command {...model.reveal} action={actions.reveal} /></div>}
        </div>
      </CatalogViewport>
    </div>
    </div>
    {originalId === image.id && kind === 'image' && image.url && <GalleryOriginalImage key={image.id} url={image.url} name={image.name}
      close={() => {
        setOriginalId(null)
        requestAnimationFrame(() => imageButton.current?.focus({ preventScroll: true }))
      }} />}
  </dialog>
}

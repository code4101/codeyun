import React, { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { formatDate, formatDuration, formatFileSize, formatResolution } from '@/features/media/imageGalleryModel'
import { copyImageToClipboard } from '@/utils/imageClipboard'
import { mediaFormat, type LocalMedia } from './localMedia'
import styles from './imageBrowser.module.css'

export type ReadMetadata = (media: LocalMedia, width: number, height: number, duration: number | null) => void

export function readVideoMetadata(media: LocalMedia, video: HTMLVideoElement, update: ReadMetadata) {
  const duration = Number.isFinite(video.duration) && video.duration >= 0 ? video.duration : null
  update(media, video.videoWidth, video.videoHeight, duration)
}

function Modal({ children, label, className, onClose }: {
  children: ReactNode
  label: string
  className: string
  onClose?: () => void
}) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const modal = ref.current
    if (!modal) return
    modal.showModal()
    return () => modal.close()
  }, [])

  return <dialog ref={ref} className={`${styles.modal} ${className}`} aria-labelledby={label}
    onCancel={event => { event.preventDefault(); event.stopPropagation(); onClose?.() }}
    onClick={event => { if (event.target === event.currentTarget) onClose?.() }}>
    {children}
  </dialog>
}

export function MediaPreview({ media, position, count, confirming, deleteError, onMove, onClose, onDelete, onMetadata }: {
  media: LocalMedia
  position: number
  count: number
  confirming: boolean
  deleteError: string
  onMove: (direction: -1 | 1) => void
  onClose: () => void
  onDelete: () => void
  onMetadata: ReadMetadata
}) {
  const titleId = useId()
  const video = useRef<HTMLVideoElement>(null)
  const zoomButton = useRef<HTMLButtonElement>(null)
  const [expanded, setExpanded] = useState(false)
  const [copying, setCopying] = useState(false)
  const [copyNotice, setCopyNotice] = useState<{ text: string; error?: boolean }>()
  const meta = [
    ['文件夹', media.folderDisplayPath ?? media.folderPath],
    ['文件名', media.name],
    ['格式', mediaFormat(media)],
    ...(media.kind === 'video' && media.duration != null ? [['时长', formatDuration(media.duration)]] : []),
    ['分辨率', formatResolution(media)],
    ['大小', formatFileSize(media.size)],
    ['修改时间', formatDate(media.modifiedAt)],
  ]

  useEffect(() => {
    if (expanded || confirming) return
    function handleArrow(event: KeyboardEvent) {
      if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return
      event.preventDefault()
      const direction = event.key === 'ArrowLeft' ? -1 : 1
      const player = video.current
      if (player) {
        const time = player.currentTime + direction * 10
        player.currentTime = Math.max(0, Number.isFinite(player.duration) ? Math.min(time, player.duration) : time)
        if (direction > 0 && player.paused) void player.play().catch(() => undefined)
        return
      }
      onMove(direction)
    }
    window.addEventListener('keydown', handleArrow, true)
    return () => window.removeEventListener('keydown', handleArrow, true)
  }, [expanded, confirming, onMove])

  useEffect(() => { setCopyNotice(undefined) }, [media.url])
  useEffect(() => {
    if (!copyNotice) return
    const timer = window.setTimeout(() => setCopyNotice(undefined), copyNotice.error ? 8000 : 3500)
    return () => window.clearTimeout(timer)
  }, [copyNotice])

  async function copy() {
    if (copying) return
    setCopying(true)
    try {
      await copyImageToClipboard(media.url)
      setCopyNotice({ text: '已复制图片，可直接粘贴' })
    } catch (error) {
      setCopyNotice({ text: error instanceof Error ? error.message : '复制图片失败', error: true })
    } finally {
      setCopying(false)
    }
  }

  return <Modal label={titleId} className={styles.preview} onClose={onClose}>
    <section>
      <header className={styles.previewHeader}>
        <div><h2 id={titleId}>{media.name}</h2><p>{media.relativePath}</p></div>
        <button type="button" className={styles.iconButton} aria-label="关闭预览" onClick={onClose}>×</button>
      </header>
      <div className={styles.previewControls}>
        <div className={styles.actions}>
          <button type="button" disabled={position <= 0} onClick={() => onMove(-1)}>上一张</button>
          <button type="button" disabled={position >= count - 1} onClick={() => onMove(1)}>下一张</button>
          <span>{position + 1} / {count}</span>
        </div>
        <div className={styles.actions}>
          {media.kind === 'image' && <button type="button" disabled={copying} onClick={() => void copy()}>
            {copying ? '正在复制…' : '复制图片'}
          </button>}
          <button type="button" className={styles.danger} onClick={onDelete}>删除本地文件</button>
        </div>
      </div>
      {deleteError && <p className={`${styles.notice} ${styles.error}`} role="alert">{deleteError}</p>}
      {copyNotice && <p className={`${styles.notice} ${copyNotice.error ? styles.error : styles.info}`}
        role={copyNotice.error ? 'alert' : 'status'}>{copyNotice.text}</p>}
      <div className={styles.previewLayout}>
        <div className={styles.stage}>
          {media.kind === 'video'
            ? <video key={media.url} ref={video} src={media.url} controls playsInline preload="metadata"
                onLoadedMetadata={event => readVideoMetadata(media, event.currentTarget, onMetadata)} />
            : <button type="button" ref={zoomButton} className={styles.previewImage}
                aria-label="点击放大查看原图" onClick={() => setExpanded(true)}>
                <img src={media.url} alt={media.name} onLoad={event => {
                  const image = event.currentTarget
                  onMetadata(media, image.naturalWidth, image.naturalHeight, null)
                }} />
              </button>}
        </div>
        <dl className={styles.metadata}>
          {meta.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
        </dl>
      </div>
    </section>
    {expanded && <ImageZoom media={media} onClose={() => {
      setExpanded(false)
      requestAnimationFrame(() => zoomButton.current?.focus({ preventScroll: true }))
    }} />}
  </Modal>
}

function ImageZoom({ media, onClose }: { media: LocalMedia; onClose: () => void }) {
  const titleId = useId()
  const [scale, setScale] = useState(1)
  const [rotation, setRotation] = useState(0)
  const [offset, setOffset] = useState({ x: 0, y: 0 })
  const [copying, setCopying] = useState(false)
  const [notice, setNotice] = useState<{ text: string; error?: boolean }>()
  const dragOrigin = useRef<{ x: number; y: number } | null>(null)
  const zoom = (difference: number) => setScale(value => Math.min(5, Math.max(.25, value + difference)))

  useEffect(() => {
    if (!notice) return
    const timer = window.setTimeout(() => setNotice(undefined), notice.error ? 8000 : 3500)
    return () => window.clearTimeout(timer)
  }, [notice])

  async function copy() {
    if (copying) return
    setCopying(true)
    try {
      await copyImageToClipboard(media.url)
      setNotice({ text: '已复制图片，可直接粘贴' })
    } catch (error) {
      setNotice({ text: error instanceof Error ? error.message : '复制图片失败', error: true })
    } finally {
      setCopying(false)
    }
  }

  return <Modal label={titleId} className={styles.zoomModal} onClose={onClose}>
    <header className={styles.previewHeader}>
      <h2 id={titleId}>原图 · {media.name}</h2>
      <button type="button" aria-label="关闭原图" className={styles.iconButton} onClick={onClose}>×</button>
    </header>
    <div className={styles.zoomStage} onWheel={event => zoom(event.deltaY < 0 ? .2 : -.2)}
      onPointerDown={event => {
        if (event.button !== 0) return
        event.currentTarget.setPointerCapture(event.pointerId)
        dragOrigin.current = { x: event.clientX - offset.x, y: event.clientY - offset.y }
      }}
      onPointerMove={event => {
        const origin = dragOrigin.current
        if (origin) setOffset({ x: event.clientX - origin.x, y: event.clientY - origin.y })
      }}
      onLostPointerCapture={() => { dragOrigin.current = null }}>
      <img src={media.url} alt={media.name} draggable={false}
        style={{ transform: `translate(${offset.x}px, ${offset.y}px) scale(${scale}) rotate(${rotation}deg)` }} />
    </div>
    <div className={styles.actions}>
      <button type="button" onClick={() => zoom(-.25)}>缩小</button>
      <button type="button" onClick={() => zoom(.25)}>放大</button>
      <button type="button" onClick={() => setRotation(value => value - 90)}>向左旋转</button>
      <button type="button" onClick={() => setRotation(value => value + 90)}>向右旋转</button>
      <button type="button" onClick={() => { setScale(1); setRotation(0); setOffset({ x: 0, y: 0 }) }}>重置</button>
      <button type="button" disabled={copying} onClick={() => void copy()}>{copying ? '正在复制…' : '复制图片'}</button>
    </div>
    {notice && <p className={styles.zoomNotice} role={notice.error ? 'alert' : 'status'} data-error={notice.error || undefined}>
      {notice.text}
    </p>}
  </Modal>
}

export function ConfirmMediaDeletion({ media, onConfirm, onCancel }: {
  media: LocalMedia
  onConfirm: () => Promise<void>
  onCancel: () => void
}) {
  const titleId = useId()
  const [pending, setPending] = useState(false)
  return <Modal label={titleId} className={styles.confirm} onClose={pending ? undefined : onCancel}>
    <h2 id={titleId}>删除本地文件</h2>
    <p>将永久删除本地文件：{media.relativePath}</p>
    <div className={styles.actions}>
      <button type="button" autoFocus disabled={pending} onClick={onCancel}>取消</button>
      <button type="button" className={styles.danger} disabled={pending} onClick={() => {
        setPending(true)
        void onConfirm().finally(() => setPending(false))
      }}>{pending ? '正在删除…' : '删除'}</button>
    </div>
  </Modal>
}

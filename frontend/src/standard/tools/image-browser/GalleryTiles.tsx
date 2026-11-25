import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { formatDuration, formatFileSize, type GalleryViewMode } from '@/features/media/imageGalleryModel'
import { estimateMasonryColumnCount, estimateMasonryItemHeight } from '@/features/media/imageGalleryMasonry'
import { mediaFormat, type LocalMedia } from './localMedia'
import { readVideoMetadata, type ReadMetadata } from './MediaPreview'
import styles from './imageBrowser.module.css'

function MediaTile({ media, masonry, onOpen, onMetadata }: {
  media: LocalMedia
  masonry: boolean
  onOpen: () => void
  onMetadata: ReadMetadata
}) {
  return <button type="button" className={masonry ? styles.masonryTile : styles.card}
    aria-label={`预览 ${media.name}`} title={media.relativePath} data-media-id={media.id} onClick={onOpen}>
    <span className={styles.thumb}>
      {media.kind === 'video'
        ? <video src={media.url} preload="metadata" muted playsInline aria-hidden="true"
            onLoadedMetadata={event => readVideoMetadata(media, event.currentTarget, onMetadata)} />
        : <img src={media.url} alt="" loading="lazy" onLoad={event => {
            const image = event.currentTarget
            onMetadata(media, image.naturalWidth, image.naturalHeight, null)
          }} />}
      <span className={styles.badge}>
        {mediaFormat(media)}
        {media.kind === 'video' && media.duration != null && ` · ${formatDuration(media.duration)}`}
      </span>
    </span>
    {!masonry && <span className={styles.cardDetail}>
      <strong>{media.name}</strong>
      <span>{media.relativePath}</span>
      <small>{formatFileSize(media.size)}</small>
    </span>}
  </button>
}

interface TilesProps {
  items: LocalMedia[]
  mode: GalleryViewMode
  thumbnailWidth: number
  onOpen: (id: string) => void
  onMetadata: ReadMetadata
}

export function GalleryTiles({ items, mode, thumbnailWidth, onOpen, onMetadata }: TilesProps) {
  const viewport = useRef<HTMLDivElement>(null)
  const content = useRef<HTMLDivElement>(null)
  const sentinel = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(0)
  const [tail, setTail] = useState(0)
  const [batches, setBatches] = useState(0)
  const columnCount = estimateMasonryColumnCount(width, thumbnailWidth)
  const masonry = mode === 'masonry'
  const limit = masonry ? columnCount * (4 + 2 * batches) : items.length

  useLayoutEffect(() => {
    const view = viewport.current
    const list = content.current
    if (!view || !list) return
    const measure = () => {
      setWidth(view.clientWidth)
      // Only the actual tiles determine whether the scroll tail is needed.
      setTail(list.scrollHeight > view.clientHeight ? view.clientHeight * .2 : 0)
    }
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(view)
    observer.observe(list)
    return () => observer.disconnect()
  }, [])

  useEffect(() => {
    const target = sentinel.current
    if (!target) return
    if (typeof IntersectionObserver !== 'function') {
      setBatches(Math.ceil(items.length / Math.max(1, columnCount)))
      return
    }
    const observer = new IntersectionObserver(entries => {
      if (!entries.some(entry => entry.isIntersecting)) return
      observer.disconnect()
      setBatches(value => value + 1)
    }, { root: viewport.current, rootMargin: '64px' })
    observer.observe(target)
    return () => observer.disconnect()
  }, [limit, items.length, columnCount])

  const columns = useMemo(() => {
    if (!masonry) return []
    const slots = Array.from({ length: columnCount }, () => ({ height: 0, media: [] as LocalMedia[] }))
    const columnWidth = width ? width / columnCount : thumbnailWidth
    for (const media of items.slice(0, limit)) {
      const destination = slots.reduce((shortest, slot) => slot.height < shortest.height ? slot : shortest)
      destination.media.push(media)
      destination.height += estimateMasonryItemHeight(media, columnWidth, 4 / 3)
    }
    return slots
  }, [masonry, items, limit, columnCount, width, thumbnailWidth])

  const renderTile = (media: LocalMedia) => <MediaTile key={media.id} media={media} masonry={masonry}
    onOpen={() => onOpen(media.id)} onMetadata={onMetadata} />

  return <div ref={viewport} className={styles.galleryScroll} tabIndex={-1}>
    <div ref={content}>
      {masonry
        ? <div className={styles.masonry} style={{ gridTemplateColumns: `repeat(${columnCount}, minmax(0, 1fr))` }}>
            {columns.map((slot, index) => <div key={index}>{slot.media.map(renderTile)}</div>)}
          </div>
        : <div className={styles.cards}
            style={{ gridTemplateColumns: `repeat(auto-fill, minmax(min(100%, ${thumbnailWidth}px), 1fr))` }}>
            {items.map(renderTile)}
          </div>}
      {limit < items.length && <div ref={sentinel} className={styles.sentinel} aria-hidden="true" />}
    </div>
    {tail > 0 && <div style={{ height: tail }} aria-hidden="true" />}
  </div>
}

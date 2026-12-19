import React, { useCallback, useRef, type MouseEvent } from 'react'
import { formatDate, formatFileSize } from '@/features/media/imageGalleryModel'
import styles from './galleryMediaCards.module.css'

export interface GalleryMediaCard {
  id: string
  name: string
  relativePath: string
  size: number
  modifiedAt: number
  kind: 'image' | 'video' | 'pdf'
  url?: string | null
  isThumbnail: boolean
  format: string
  duration?: string
  placeholder: string
  weight?: number
  updatingWeight: boolean
  showDelete: boolean
  deleting: boolean
  showReader: boolean
  openingReader: boolean
}

export type GalleryCardLayout =
  | { mode: 'grid'; width: number; cards: readonly GalleryMediaCard[] }
  | { mode: 'masonry'; columnCount: number; columns: readonly (readonly GalleryMediaCard[])[] }

export interface GalleryCardActions {
  open: (id: string) => void
  remove: (id: string) => void
  read: (id: string) => void
  adjustWeight: (id: string, delta: number) => void
  imageLoaded: (id: string, event: Event) => void
  videoLoaded: (id: string, event: Event) => void
  register: (id: string, element: HTMLElement | null, previous: HTMLElement | null) => void
}

export function GalleryMediaCards({ layout, actions }: { layout: GalleryCardLayout; actions: GalleryCardActions }) {
  if (layout.mode === 'grid') return <div className={styles.galleryGrid}
    style={{ gridTemplateColumns: `repeat(auto-fill, minmax(${layout.width}px, 1fr))` }}>
    {layout.cards.map(card => <MediaCard key={card.id} card={card} actions={actions} />)}
  </div>

  if (!layout.columns.some(column => column.length)) return <div className={styles.galleryLoadingInline}>缩略图加载中</div>
  return <div className={styles.galleryMasonry} style={{ gridTemplateColumns: `repeat(${layout.columnCount}, minmax(0, 1fr))` }}>
    {layout.columns.map((column, index) => <div className={styles.masonryColumn} key={index}>
      {column.map(card => <MediaCard key={card.id} card={card} actions={actions} masonry />)}
    </div>)}
  </div>
}

function MediaCard({ card, actions, masonry = false }: { card: GalleryMediaCard; actions: GalleryCardActions; masonry?: boolean }) {
  const { id, name, relativePath, size, modifiedAt, kind, url, isThumbnail } = card
  const mounted = useRef<HTMLElement | null>(null)
  const { register } = actions
  const bind = useCallback((node: HTMLElement | null) => {
    register(id, node, mounted.current)
    mounted.current = node
  }, [id, register])

  const stop = (event: MouseEvent) => { event.stopPropagation() }
  return <article ref={bind} data-image-id={id} className={masonry ? styles.masonryItem : styles.imageCard}
    role="button" tabIndex={0} onClick={() => actions.open(id)} onKeyDown={event => {
      if (event.target !== event.currentTarget || (event.key !== 'Enter' && event.key !== ' ')) return
      event.preventDefault()
      actions.open(id)
    }}>
    <div className={masonry ? styles.masonryFrame : styles.thumbFrame}>
      {kind === 'pdf' ? <div className={`${styles.documentPlaceholder}${masonry ? ` ${styles.isMasonry}` : ''}`}>
        <span className={styles.documentPlaceholderIcon}>PDF</span>
      </div> : !url ? <div className={styles.thumbPlaceholder}>{card.placeholder}</div>
        : kind === 'video' && !isThumbnail
          ? <video className={`${styles.thumbMedia} ${styles.thumbVideo}`} src={url} preload="metadata" muted playsInline
            onLoadedMetadata={event => actions.videoLoaded(id, event.nativeEvent)} />
          : <img className={styles.thumbMedia} src={url} alt={name} loading="lazy"
            onLoad={event => actions.imageLoaded(id, event.nativeEvent)} />}

      <div className={styles.mediaBadgeGroup}>
        <span className={styles.mediaKindBadge}>{card.format}</span>
        {card.duration && <span className={styles.mediaDurationBadge}>{card.duration}</span>}
      </div>
      {card.showDelete && <button type="button" className={styles.mediaQuickDeleteButton} disabled={card.deleting}
        aria-label={`删除${name}`} onClick={event => { stop(event); actions.remove(id) }}>删</button>}
      {card.showReader && <button type="button" className={styles.mediaOpenReaderButton} disabled={card.openingReader}
        onClick={event => { stop(event); actions.read(id) }}>阅读</button>}
      {card.weight !== undefined && <div className={styles.mediaWeightPanel} onClick={stop}>
        <button type="button" className={styles.mediaWeightButton} disabled={card.updatingWeight} aria-label="减少权重"
          onClick={() => actions.adjustWeight(id, -1)}><WeightArrow direction={-1} /></button>
        <span className={styles.mediaWeightValue}>{card.weight}</span>
        <button type="button" className={styles.mediaWeightButton} disabled={card.updatingWeight} aria-label="增加权重"
          onClick={() => actions.adjustWeight(id, 1)}><WeightArrow direction={1} /></button>
      </div>}
    </div>
    {!masonry && <div className={styles.imageMeta}>
      <div className={styles.imageName} title={name}>{name}</div>
      <div className={styles.imagePath} title={relativePath}>{relativePath}</div>
      <div className={styles.imageSubline}><span>{formatFileSize(size)}</span><span>{formatDate(modifiedAt)}</span></div>
    </div>}
  </article>
}

function WeightArrow({ direction }: { direction: -1 | 1 }) {
  return <svg viewBox="0 0 8 8" aria-hidden="true"><path d={direction < 0 ? 'm5.5 1-3 3 3 3' : 'm2.5 1 3 3-3 3'} /></svg>
}

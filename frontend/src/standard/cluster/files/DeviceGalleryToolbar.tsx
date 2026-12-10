import React, { useId, useRef, type ComponentProps, type CSSProperties, type ReactNode } from 'react';
import { StandardPagination } from '@/components/StandardPagination';
import { useHoverIntent } from '@/components/overlay/useHoverIntent';
import type { GalleryControls } from '@/features/media/components/galleryWorkspaceViews';
import styles from './deviceGalleryToolbar.module.css';

export interface MediaIndexHint {
  label: string;
  tone: 'ready' | 'active';
  loading: boolean;
  detail: string;
}

type PaginationProps = ComponentProps<typeof StandardPagination>;

function ScaleSlider({ value, change }: { value: number; change: (value: number) => void }) {
  const progress = `${(value - 10) / 90 * 100}%`;
  return <div className={`media-toolbar-slider ${styles.slider}`} style={{ '--scale-progress': progress } as CSSProperties}>
    <input type="range" className={styles.range} aria-label="缩放比例" aria-valuetext={`${value}%`}
      min={10} max={100} step={5} value={value} onChange={event => change(event.currentTarget.valueAsNumber)} />
    <span className={styles.rangeHint} aria-hidden="true">{value}</span>
  </div>;
}

function MediaIndex({ index }: { index: MediaIndexHint }) {
  const description = useId();
  const detail = useRef<HTMLSpanElement>(null);
  const { open, openNow, closeNow, triggerHandlers, overlayHandlers }
    = useHoverIntent({ openDelay: 120, closeDelay: 220, overlayRef: detail });
  return <div className={`${styles.group} ${styles.index}`}>
    <span className={styles.label}>视觉索引</span>
    <span className={styles.pill} data-tone={index.tone}>
      {index.loading && <svg className={styles.spinner} viewBox="0 0 16 16" aria-hidden="true">
        <path d="M14 8a6 6 0 1 1-6-6" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
      </svg>}
      {index.label}
    </span>
    <div className={styles.help} data-open={open}>
      <button type="button" aria-label="视觉索引说明" aria-describedby={open ? description : undefined}
        {...triggerHandlers} onFocus={openNow} onBlur={closeNow}
        onClick={() => { if (open) closeNow(); else openNow() }}>
        <svg viewBox="0 0 16 16" aria-hidden="true">
          <circle cx="8" cy="8" r="6.5" fill="currentColor" />
          <path d="M6.3 6a1.7 1.7 0 1 1 2.8 1.3C8.3 7.9 8 8.3 8 9v.2M8 11.3h.01"
            fill="none" stroke="white" strokeWidth="1.2" strokeLinecap="round" />
        </svg>
      </button>
      <span ref={detail} id={description} role="tooltip" className={styles.indexHint} {...overlayHandlers}>{index.detail}</span>
    </div>
  </div>;
}

export function DeviceGalleryPagination({ pagination, footer = false }: { pagination: PaginationProps; footer?: boolean }) {
  return <div className={`${styles.pagination} ${footer ? styles.footer : `media-pagination-inline ${styles.inline}`}`}>
    <StandardPagination {...pagination} />
  </div>;
}

export function DeviceGalleryToolbar({ controls, duration, index, pagination, after }: {
  controls: GalleryControls;
  duration: string;
  index: MediaIndexHint | null;
  pagination: PaginationProps | null;
  after?: ReactNode;
}) {
  const { thumbnailScale, viewMode, setThumbnailScale, setViewMode } = controls;
  return <div className={`media-top-toolbar ${styles.toolbar}`}>
    <div className={styles.left}>
      {pagination && <>
        <div className={`${styles.group} ${styles.mode}`} role="group" aria-label="媒体布局">
          <button type="button" aria-pressed={viewMode === 'masonry'} onClick={() => setViewMode('masonry')}>瀑布流</button>
          <button type="button" aria-pressed={viewMode === 'grid'} onClick={() => setViewMode('grid')}>卡片</button>
        </div>
        <div className={`${styles.group} ${styles.scale}`}>
          <span className={styles.label}>缩放比例</span>
          <ScaleSlider value={thumbnailScale} change={setThumbnailScale} />
          <span className={styles.value}>{thumbnailScale}%</span>
        </div>
        <div className={`${styles.group} ${styles.duration}`}>
          <span className={styles.label}>总时长</span>
          <span className={styles.value}>{duration}</span>
        </div>
        {index && <MediaIndex index={index} />}
      </>}
    </div>
    {pagination && <DeviceGalleryPagination pagination={pagination} />}
    {after}
  </div>;
}

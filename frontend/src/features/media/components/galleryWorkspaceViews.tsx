import React, { memo, type ComponentProps, type ReactNode } from 'react';
import { createRoot } from 'react-dom/client';
import { GalleryMediaCards } from './GalleryMediaCards';
import { GalleryPreview } from './GalleryPreview';
import { ImageGallerySidebarPanel } from './ImageGallerySidebarPanel';
import type { GalleryViewMode } from '../imageGalleryModel';
import styles from './galleryWorkspace.module.css';

const MediaCards = memo(GalleryMediaCards);

export interface GalleryControls {
  thumbnailScale: number;
  viewMode: GalleryViewMode;
  setThumbnailScale: (value: number) => void;
  setViewMode: (value: GalleryViewMode) => void;
}

interface GalleryWorkspaceViewProps {
  topPanels: boolean;
  sidebar: ComponentProps<typeof ImageGallerySidebarPanel> | null;
  cards: ComponentProps<typeof GalleryMediaCards> | null;
  preview: ComponentProps<typeof GalleryPreview> | null;
  empty: { badge: string; title: string; description: string; steps: string[] } | null;
  emptyText: string;
  summary: { label: boolean; count: number; unit: string } | null;
  folder: string | null;
  keyword: string;
  bindTop?: (element: HTMLElement | null) => void;
  controls?: ReactNode;
  footer?: ReactNode;
  bindScroll: (element: HTMLDivElement | null) => void;
  onScroll: () => void;
  bindLoadMore?: (element: HTMLDivElement | null) => void;
}

function GalleryWorkspaceView({
  topPanels, sidebar, cards, preview, empty, emptyText,
  summary, folder, keyword, bindTop, controls, footer, bindScroll, onScroll, bindLoadMore,
}: GalleryWorkspaceViewProps) {
  const sidebarContent = sidebar && <div><ImageGallerySidebarPanel {...sidebar} /></div>;
  return <>
    {empty ? <section className={styles.empty}>
      <div className={styles.emptyBadge}>{empty.badge}</div>
      <h2>{empty.title}</h2>
      <p>{empty.description}</p>
      {empty.steps.length > 0 && <div className={styles.emptySteps}>
        {empty.steps.map(step => <span key={step}>{step}</span>)}
      </div>}
    </section> : <section className={`workspace ${styles.workspace}${sidebar ? '' : ` ${styles.collapsed}`}${topPanels ? ` is-top-panels-layout ${styles.topLayout}` : ''}`}>
      {topPanels ? (sidebar || bindTop) && <div className={`${styles.topPanels}${sidebar && bindTop ? '' : ` ${styles.singlePanel}`}`}>
        {sidebarContent && <section className={styles.sidebar}>{sidebarContent}</section>}
        {bindTop && <section className={styles.topPanel} ref={bindTop} />}
      </div> : sidebarContent && <aside className={styles.sidebar}>{sidebarContent}</aside>}

      <main className={`gallery-panel ${styles.gallery}`}>
        {controls && <div className={styles.controls}>{controls}</div>}
        {!topPanels && bindTop && <div className={styles.top} ref={bindTop} />}
        {(summary || folder !== null || keyword) && <div className={styles.toolbar}><div>
          {summary && <>
            {summary.label && <div className={styles.sectionLabel}>浏览结果</div>}
            <h2>{summary.count} {summary.unit}</h2>
          </>}
          {(folder !== null || keyword) && <p>
            {folder !== null && <>目录筛：{folder}</>}
            {keyword && <>{folder !== null && <span> · </span>}搜索：{keyword}</>}
          </p>}
        </div></div>}
        {cards ? <div className={`gallery-scroll ${styles.scroll}`} ref={bindScroll} tabIndex={-1} onScroll={onScroll}>
          <div><MediaCards {...cards} /></div>
          {bindLoadMore && <div className={`gallery-load-more-sentinel ${styles.loadMore}`} ref={bindLoadMore} aria-hidden="true" />}
        </div> : <div className={styles.emptyInline}><div className={styles.emptyInlineText}>{emptyText}</div></div>}
      </main>
    </section>}
    {footer}
    {preview && <GalleryPreview {...preview} />}
  </>;
}

export function mountGalleryWorkspaceViews(host: HTMLDivElement) {
  const root = createRoot(host);
  return {
    render(props: GalleryWorkspaceViewProps) {
      root.render(<GalleryWorkspaceView {...props} />);
    },
    unmount() {
      // The file route can unmount the Vue workspace during its own React commit.
      queueMicrotask(() => root.unmount());
    },
  };
}

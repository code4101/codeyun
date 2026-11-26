import React, { lazy, Suspense } from 'react';
import type { GallerySortProgramBarProps } from '@/features/media/components/GallerySortProgramBar';
import styles from './deviceGallerySortTools.module.css';

const SortEditor = lazy(() => import('@/features/media/components/GallerySortProgramBar')
  .then(module => ({ default: module.GallerySortProgramBar })));

interface SortSectionProps {
  title: string;
  summary: string;
  open: boolean;
  toggle: () => void;
  editor: Omit<GallerySortProgramBarProps, 'title'>;
}

function SortSection({ title, summary, open, toggle, editor }: SortSectionProps) {
  return <>
    <section className={`sort-summary-card ${styles.summary}`}>
      <div className={styles.copy}>
        <span className={styles.title}>{title}</span>
        <p className={styles.text}>{summary}</p>
      </div>
      <button type="button" className={`el-button el-button--small is-text ${styles.toggle}`}
        onClick={toggle}><span>{open ? '收起编辑器' : '编辑排序'}</span></button>
    </section>
    {open && <div><Suspense fallback={null}><SortEditor title={title} {...editor} /></Suspense></div>}
  </>;
}

export function DeviceGallerySortTools({ directory, media }: {
  directory?: SortSectionProps;
  media?: SortSectionProps;
}) {
  return <div className={styles.stack}>
    {directory && <SortSection {...directory} />}
    {media && <SortSection {...media} />}
  </div>;
}

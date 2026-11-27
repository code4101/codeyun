import React, { useEffect, useRef, type CSSProperties } from 'react'
import { StandardPagination } from '@/components/StandardPagination'
import { registerContextMenuSurface } from '@/utils/contextMenu'
import type { WikiActivityPeriod, WikiCatalogRow, WikiCatalogSidebarSnapshot } from './wikiCatalogContract'

const emptyMessages = { gongfa: '没有匹配功法', activity: '没有匹配活动', document: '没有已有文档的活动' }

function RowContent({ row }: { row: WikiCatalogRow }) {
  return <>
    <span className="object-row-icon">
      <span className="icon-fallback">{row.iconText}</span>
      {row.iconUrl && <img key={row.iconUrl} src={row.iconUrl} alt={row.name} loading="lazy"
        onLoad={({ currentTarget }) => {
          currentTarget.style.display = ''
          currentTarget.parentElement?.classList.add('icon-loaded')
        }}
        onError={({ currentTarget }) => {
          currentTarget.style.display = 'none'
          currentTarget.parentElement?.classList.remove('icon-loaded')
        }} />}
    </span>
    <span className="object-row-main">
      <span className="object-row-title">{row.name}</span>
      <span className="object-row-meta">
        {row.quality && <span className="quality-label" title={row.quality.title}
          dangerouslySetInnerHTML={{ __html: row.quality.html }} />}
        {row.meta}
      </span>
      <span className="object-row-preview">{row.preview}</span>
    </span>
  </>
}

function ActivityPeriod({ period, selected, select }: { period: WikiActivityPeriod; selected: string; select(id: string): void }) {
  const { days, rows } = period
  return <div className="activity-period-view">
    <section className="activity-period-board">
      <div className="activity-period-head"><h4>{period.title}</h4><span>{rows.length} 项</span></div>
      <div ref={period.setScrollElement} className="activity-period-scroll">
        <div className="activity-period-grid" style={period.gridStyle as CSSProperties}>
          <div className="activity-period-days">
            {days.map(day => <div key={day.key} className={`activity-period-day${day.isToday ? ' today' : ''}`}>
              <strong>{day.dayLabel}</strong><span>{day.weekdayLabel}</span>
            </div>)}
          </div>
          <div className="activity-period-lanes">
            {days.map(day => <div key={day.key} className={`activity-period-column${day.isToday ? ' today' : ''}`} />)}
            {rows.map(row => <button key={row.key} type="button"
              className={`activity-period-block${row.id === selected ? ' selected' : ''}`}
              style={{ left: `${row.left}%`, width: `${row.width}%`, top: row.top }}
              title={`${row.name} · ${row.rangeLabel}`} onClick={() => select(row.id)}>
              {row.segments.map(segment => <span key={segment.key} className={`activity-period-segment stage-${segment.kind}`}
                style={{ left: `${segment.left}%`, width: `${segment.width}%` }} title={segment.label} />)}
              <span className="activity-period-block-text"
                style={{ left: `${row.labelLeft}%`, top: row.labelTop, width: `${row.labelWidth}%` }}>
                <span>{row.name}</span><small>{row.rangeLabel}</small>
              </span>
            </button>)}
          </div>
        </div>
      </div>
    </section>
  </div>
}

export function WikiCatalogSidebar({ content, loading, selectedId, select, showContextMenu, pagination }: WikiCatalogSidebarSnapshot) {
  const scroll = useRef<HTMLDivElement>(null)
  const contextMenu = content.kind === 'gongfa'
  useEffect(() => {
    if (contextMenu && scroll.current) return registerContextMenuSurface(scroll.current, { selector: '.object-row' })
  }, [contextMenu])
  return <>
    <div ref={scroll} className="object-list-scroll wiki-catalog-scroll">
      {content.kind === 'period'
        ? content.period ? <ActivityPeriod period={content.period} selected={selectedId} select={select} />
          : <div className="empty-state">没有匹配活动</div>
        : <>
          {content.rows.map(row => {
            const classes = `object-row${row.id === selectedId ? ' selected' : ''}${row.stale ? ' stale' : ''}`
            const open = () => select(row.id)
            return content.kind === 'document'
              ? <div key={row.id} className={`${classes} activity-document-row`} role="button" tabIndex={0} onClick={open}
                onKeyDown={event => {
                  if (event.target !== event.currentTarget || (event.key !== 'Enter' && event.key !== ' ')) return
                  event.preventDefault()
                  open()
                }}>
                <RowContent row={row} />
                {row.documentHref && <a href={row.documentHref} className="activity-document-open"
                  title="打开独立文档" aria-label="打开独立文档" target="_blank" rel="noopener noreferrer"
                  onClick={event => event.stopPropagation()}>
                  <svg viewBox="0 0 1024 1024" aria-hidden="true">
                    <path fill="currentColor" d="M768 256H353.6a32 32 0 1 1 0-64H800a32 32 0 0 1 32 32v448a32 32 0 0 1-64 0z" />
                    <path fill="currentColor" d="M777.344 201.344a32 32 0 0 1 45.312 45.312l-544 544a32 32 0 0 1-45.312-45.312z" />
                  </svg>
                </a>}
              </div>
              : <button key={row.id} type="button" className={classes} onClick={open}
                onContextMenu={contextMenu ? event => showContextMenu(event.nativeEvent, row.id) : undefined}>
                <RowContent row={row} />
              </button>
          })}
          {!loading && !content.rows.length && <div className="empty-state">{emptyMessages[content.kind]}</div>}
        </>}
    </div>
    {pagination && <div className="object-pagination wiki-catalog-pagination"><StandardPagination {...pagination} /></div>}
  </>
}

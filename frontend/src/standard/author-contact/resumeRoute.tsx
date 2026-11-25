import React, { Fragment, useCallback, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore, type CSSProperties } from 'react'
import api from '@/api'
import { useCatalogResource } from '@/components/catalog/useCatalogResource'
import type { ReactRouteServices } from '@/router/reactRoute'
import { ResumeCard } from './ResumeCard'
import { ResumeScrollRail } from './ResumeScrollRail'
import { buildResumeTimeline, type ResumeEntry, type ResumeLane, type ResumeOrder } from './resume'
import './resume.css'

type Lane = ResumeLane['key']
type ResumeContent = Record<Lane, ResumeEntry[]>
const dateTrack = (row: number) => 2 * row + 1
const cardId = (lane: Lane, id: string) => `resume-${lane}-${id}`

async function loadResume(signal: AbortSignal): Promise<ResumeContent> {
  const { data } = await api.get<{ experiences: ResumeEntry[]; thoughts: ResumeEntry[] }>('/admin/author-resume', { signal })
  // The frontend and API deploy independently. Older records have one date.
  const normalize = (rows: ResumeEntry[]) => rows.map(row => ({ ...row, endDate: row.endDate ?? row.startDate }))
  return { experience: normalize(data.experiences), thought: normalize(data.thoughts) }
}

export default function ResumeRoute({ account }: ReactRouteServices) {
  const { user, token } = useSyncExternalStore(account.subscribe, account.getSnapshot)
  return token && user?.is_superuser ? <PrivateResume key={account.getGeneration()} /> : <ResumeStatus />
}

function ResumeStatus({ loading, retry }: { loading?: boolean; retry?: () => void }) {
  return <main className="public-contact">
    <h1>我的简历</h1>
    {loading && <p className="private-status" role="status">正在加载完整履历…</p>}
    {retry && <p className="private-status" role="alert">完整履历加载失败。<button type="button" onClick={retry}>重试</button></p>}
  </main>
}

function PrivateResume() {
  const { data, loading, error, retry } = useCatalogResource(loadResume)
  return data ? <ResumeTimeline content={data} /> : <ResumeStatus loading={loading} retry={error ? retry : undefined} />
}

function ResumeTimeline({ content }: { content: ResumeContent }) {
  const [entries, setEntries] = useState(content)
  const [view, setView] = useState<'both' | Lane>('both')
  const [order, setOrder] = useState<ResumeOrder>('asc')
  const timelineRoot = useRef<HTMLDivElement>(null)
  const scrollTarget = useRef<string | null>(null)
  const lanes = useMemo<ResumeLane[]>(() => [
    { key: 'experience', label: '历练', entries: entries.experience },
    { key: 'thought', label: '想法', entries: entries.thought },
  ], [entries])
  const enabled = (lane: Lane) => view === 'both' || view === lane
  const timeline = useMemo(() => buildResumeTimeline(lanes.filter(lane => view === 'both' || view === lane.key), order), [lanes, view, order])
  const rowTracks = timeline.gaps.map(gap => `minmax(18px, auto) ${gap}px`).join(' ')
  const orderLabel = order === 'asc' ? '从早到晚，点击改为从晚到早' : '从晚到早，点击改为从早到晚'

  useLayoutEffect(() => {
    const root = timelineRoot.current
    if (root && root.getBoundingClientRect().top < 0) root.scrollIntoView({ block: 'start' })
  }, [order])

  useLayoutEffect(() => {
    if (!scrollTarget.current) return
    document.getElementById(scrollTarget.current)?.scrollIntoView({ block: 'nearest' })
    scrollTarget.current = null
  }, [entries])

  const updateEntry = useCallback((lane: Lane, entry: ResumeEntry, previous: ResumeEntry) => {
    if (previous.startDate !== entry.startDate || previous.endDate !== entry.endDate) scrollTarget.current = cardId(lane, entry.id)
    setEntries(current => ({ ...current, [lane]: current[lane].map(row => row.id === entry.id ? entry : row) }))
  }, [])

  function switchLane(lane: Lane) {
    setView(current => {
      if (current === lane) return current
      if (current !== 'both') return 'both'
      return lane === 'experience' ? 'thought' : 'experience'
    })
  }

  return <main className="author-page" aria-label="我的简历">
    <div className="resume-sheet">
      <div className={`resume-layout view-${view}`}>
        <header className="lane-headings" aria-label="简历分类">
          {lanes.map(lane => <Fragment key={lane.key}>
            <button type="button" className={lane.key} aria-pressed={enabled(lane.key)} aria-disabled={view === lane.key}
              title={view === lane.key ? '至少保留一个模块' : undefined} onClick={() => switchLane(lane.key)}>{lane.label}</button>
            {lane.key === 'experience' && <button type="button" className="timeline-order" aria-label={orderLabel} title={orderLabel}
              onClick={() => setOrder(current => current === 'asc' ? 'desc' : 'asc')}>
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d={order === 'asc' ? 'M12 21V3 M6 9l6-6 6 6' : 'M12 3v18 M6 15l6 6 6-6'} />
              </svg>
            </button>}
          </Fragment>)}
        </header>
        <ResumeScrollRail />
        <div id="resume-timeline" ref={timelineRoot} className="resume-timeline" style={{ '--date-tracks': rowTracks } as CSSProperties}>
          {timeline.items.map(item => <ResumeCard key={`${item.lane}:${item.entry.id}`} entry={item.entry} lane={item.lane}
            entryId={cardId(item.lane, item.entry.id)} reverse={item.firstDate !== item.entry.startDate} onSaved={updateEntry}
            className={`timeline-item ${item.lane}${item.lastDate ? ' has-range' : ''}`}
            style={{ gridRow: `${dateTrack(item.top)} / ${dateTrack(item.bottom) + 1}`, '--slot': item.slot, '--slots': item.slots,
              '--range-space': `${item.rangeSpace}px` } as CSSProperties} />)}
        </div>
      </div>
    </div>
  </main>
}

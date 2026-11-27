import React, { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import {
  collectFanxiuExchangeActivity, getFanxiuExchangeActivityRankings, getFanxiuExchangeActivitySnapshot,
  getFanxiuExchangeActivityTasks, type FanxiuExchangeActivityDetail, type FanxiuExchangeActivitySnapshot,
  type FanxiuExchangeActivityTaskSnapshot, type FanxiuExchangeRankingPage,
} from '@/api/fanxiu/activities'
import type { AccountSession } from '@/features/account/accountSession'
import { formatChineseCompactNumber as formatNumber } from '@/utils/numberFormat'
import { ActivityToolbar } from '../components/ActivityToolbar'
import { canEditFanxiuActivity, formatActivityUpdatedAt, isActivityCollectibleToday, shouldAutoCollectActivity } from '../components/activityStatus'
import { DANDAO_WENDING_OFFICIAL_NAME } from '../dandao-wending/model'
import { LIANTI_FAXIANG_OFFICIAL_NAME } from '../lianti-faxiang/model'
import { rankingError } from '../schedule/rankingError'
import { RankingResults } from '../schedule/RankingResults'

const kinds = {
  'lianti-faxiang': { label: LIANTI_FAXIANG_OFFICIAL_NAME, task: '淬体任务', score: '炼体积分', empty: '尚未读取到本期淬体任务' },
  'dandao-wending': { label: DANDAO_WENDING_OFFICIAL_NAME, task: '熟练度任务', score: '炼丹熟练度', empty: '尚未读取到本期熟练度任务' },
}
type MilestoneKind = keyof typeof kinds
type Details = { tasks?: FanxiuExchangeActivityTaskSnapshot; rankings?: FanxiuExchangeRankingPage; error: string }

async function loadDetails(type: MilestoneKind, id: string): Promise<Details> {
  const requests = [
    getFanxiuExchangeActivityTasks(type, id),
    getFanxiuExchangeActivityRankings(type, id, 1, 100, 'personal'),
  ] as const
  if (type === 'lianti-faxiang') {
    const [tasks, rankings] = await Promise.all(requests)
    return { tasks, rankings, error: '' }
  }
  // 丹道问鼎保留独立可读的快照，任务与榜单允许单侧失败。
  const [tasks, rankings] = await Promise.allSettled(requests)
  return {
    tasks: tasks.status === 'fulfilled' ? tasks.value : undefined,
    rankings: rankings.status === 'fulfilled' ? rankings.value : undefined,
    error: [tasks, rankings].flatMap(result => result.status === 'rejected'
      ? [rankingError(result.reason, '读取失败')] : []).join('；'),
  }
}

function MilestoneTasks({ type, tasks, rankings }: { type: MilestoneKind } & Details) {
  const kind = kinds[type]
  const isBody = type === 'lianti-faxiang'
  const rows = tasks?.items ?? []
  const selfScore = rankings?.items.find(row => row.is_self)?.score
  const current = selfScore ?? (rows.length ? Math.max(...rows.map(row => row.progress), ...(isBody ? [0] : []))
    : isBody ? 0 : null)
  const next = rows.find(row => current != null && row.target > current && (!isBody || row.must_get))
  return <section className="activity-milestone-tasks" aria-label={kind.task}>
    <header>
      <h3>{kind.task}</h3>
      <span>当前{kind.score} {current == null ? '尚未读取' : formatNumber(current)}
        {next ? ` ，距下一${isBody ? '必拿' : ''}档还差 ${formatNumber(next.target - (current ?? 0))}`
          : isBody ? ' ，已达到全部必拿档' : rows.length && current != null ? ' ，已达到全部任务档' : ''}
        {tasks?.captured_at && ` ，最后读取 ${formatActivityUpdatedAt(tasks.captured_at)}`}
      </span>
    </header>
    {tasks && !tasks.complete && <div className="activity-milestone-warning" role="alert">
      {tasks.reason || '本期任务尚未完整读取'}
    </div>}
    <div className="schedule-ranking-scroll">
      <table aria-label={kind.task}>
        <thead><tr><th className="number-cell">档次</th><th className="number-cell">累计{kind.score}</th>
          <th>状态</th><th>标记</th></tr></thead>
        <tbody>
          {rows.map(row => {
            const reached = row.finished || row.target <= (current ?? 0)
            return <tr key={row.task_id} className={reached ? 'is-self' : undefined}>
              <td className="number-cell">{row.order}</td><td className="number-cell">{formatNumber(row.target)}</td>
              <td>{reached ? '已达成' : '未达成'}</td><td>{row.must_get ? '必拿' : ''}</td>
            </tr>
          })}
          {!rows.length && <tr><td colSpan={4} className="empty-cell">{kind.empty}</td></tr>}
        </tbody>
      </table>
    </div>
  </section>
}

export function MilestoneRankingDetails({ type, initialSnapshot, account, generation }: {
  type: MilestoneKind
  initialSnapshot: FanxiuExchangeActivitySnapshot | null
  account: AccountSession
  generation: number
}) {
  const { user } = useSyncExternalStore(account.subscribe, account.getSnapshot)
  const [snapshot, setSnapshot] = useState(type === 'dandao-wending' ? initialSnapshot : null)
  const [details, setDetails] = useState<Details>({ error: '' })
  const [pending, setPending] = useState(true)
  const [requested, setRequested] = useState<{ id: string }>()
  const [collecting, setCollecting] = useState(false)
  const [notice, setNotice] = useState<{ text: string; success: boolean } | null>(null)
  const active = useRef(false)
  const collectionPending = useRef(false)
  const initialSettled = useRef(false)
  const selected = snapshot?.selected_activity
  const kind = kinds[type]
  const canCollect = canEditFanxiuActivity(user) && isActivityCollectibleToday(selected)

  useLayoutEffect(() => {
    active.current = true
    return () => { active.current = false }
  }, [])

  useEffect(() => {
    let stale = false
    const isCurrent = () => !stale && account.getGeneration() === generation
    async function load() {
      try {
        const next = !requested && type === 'dandao-wending' && initialSnapshot
          ? initialSnapshot : await getFanxiuExchangeActivitySnapshot(type, requested?.id)
        if (!isCurrent()) return
        setSnapshot(next)
        const id = next.selected_activity?.id
        const result = id ? await loadDetails(type, id) : { error: `暂无${kind.label}活动实例` }
        if (isCurrent()) setDetails(result)
      } catch (error) {
        if (isCurrent()) setDetails({ error: rankingError(error, `读取${kind.label}数据失败`) })
      } finally {
        if (isCurrent()) setPending(false)
      }
    }
    void load()
    return () => { stale = true }
  }, [account, generation, initialSnapshot, kind.label, requested, type])

  useEffect(() => {
    if (!notice) return
    const timeout = window.setTimeout(() => setNotice(null), 3000)
    return () => window.clearTimeout(timeout)
  }, [notice])

  async function collect(activity: FanxiuExchangeActivityDetail, feedback: boolean) {
    const isCurrent = () => active.current && account.getGeneration() === generation
    if (!isCurrent() || collectionPending.current || !canEditFanxiuActivity(account.getSnapshot().user) ||
      !isActivityCollectibleToday(activity)) return
    collectionPending.current = true
    setCollecting(true)
    if (feedback) setNotice(null)
    try {
      const result = await collectFanxiuExchangeActivity(type, activity.id)
      if (!isCurrent()) return
      setSnapshot(previous => previous ? { ...previous, selected_activity: result } : previous)
      const updated = await loadDetails(type, activity.id)
      if (!isCurrent()) return
      setDetails(updated)
      if (feedback) setNotice({ success: true, text: `已更新${kind.label}任务与榜单` })
    } catch (error) {
      if (feedback && isCurrent()) setNotice({ success: false, text: rankingError(error, '更新失败') })
    } finally {
      collectionPending.current = false
      if (isCurrent()) setCollecting(false)
    }
  }

  useEffect(() => {
    if (pending || initialSettled.current) return
    initialSettled.current = true
    if (!requested && selected && canCollect &&
      shouldAutoCollectActivity(selected, [selected.captured_at, details.tasks?.captured_at, details.rankings?.last_captured_at])) {
      void collect(selected, false)
    }
  })

  return <div className="activity-milestone-ranking">
    <ActivityToolbar activities={snapshot?.activities ?? []} value={(pending && requested?.id) || selected?.id || ''}
      onSelect={id => { if (id !== selected?.id || pending) { setPending(true); setRequested({ id }) } }}
      collection={canCollect && selected ? { pending: collecting, disabled: pending,
        onCollect: () => { void collect(selected, true) } } : undefined} />
    <div className="activity-milestone-content" aria-busy={pending}>
      {details.error && <div className="activity-milestone-warning" role="alert">{details.error}</div>}
      {notice && <div className={`activity-milestone-notice${notice.success ? ' success' : ''}`}
        role={notice.success ? 'status' : 'alert'}>{notice.text}</div>}
      {selected && <>
        <MilestoneTasks type={type} {...details} />
        <RankingResults rows={details.rankings?.items ?? []} capturedAt={details.rankings?.last_captured_at}
          activityHeading scoreLabel={kind.score} rewardRatioLabel={type === 'lianti-faxiang' ? '丹均积分' : undefined}
          emptyText="尚未参与或个人榜尚未加载" />
      </>}
      {pending && <div className="activity-milestone-loading" role="status" aria-label="正在读取活动">
        <span className="fanxiu-activity-spinner" aria-hidden="true" />
      </div>}
    </div>
  </div>
}

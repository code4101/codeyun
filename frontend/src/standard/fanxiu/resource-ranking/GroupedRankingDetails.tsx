import React, { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import {
  collectFanxiuExchangeActivity, collectFanxiuLingchongJingwuResources, getFanxiuExchangeActivityRankings,
  getFanxiuExchangeActivitySnapshot, getFanxiuLingchongJingwuResources, getFanxiuLingchongJingwuTasks,
  getFanxiuYuandingSanshengTasks, type FanxiuExchangeActivitySnapshot, type FanxiuExchangeRankingPage,
  type FanxiuLingchongJingwuResourceItem, type FanxiuLingchongJingwuResourceSnapshot,
  type FanxiuLingchongJingwuTaskSnapshot, type FanxiuYuandingSanshengTaskMilestone,
} from '@/api/fanxiu/activities'
import type { AccountSession } from '@/features/account/accountSession'
import { formatChineseCompactNumber as formatNumber } from '@/utils/numberFormat'
import { ActivityToolbar } from '../components/ActivityToolbar'
import { canEditFanxiuActivity, formatActivityUpdatedAt, isActivityCollectibleToday, shouldAutoCollectActivity } from '../components/activityStatus'
import { TalentPillMilestoneTable } from '../components/TalentPillMilestoneTable'
import { rankingError } from '../schedule/rankingError'
import { RankingResults } from '../schedule/RankingResults'
import './groupedRanking.css'

const activities = {
  'yuanding-sansheng': {
    label: '缘定三生', score: '联姻评分', ratio: '丹均评分', emptyName: '缘定三生',
    comparative: { title: '分组排名', subjectLabel: '位面', emptyText: '分组榜尚未加载' },
    updateSuccess: '已从游戏更新联姻榜单', updateError: '更新榜单失败',
  },
  'lingchong-jingwu': {
    label: '灵宠竞武', score: '资质积分', ratio: '每颗天资丹所需积分', emptyName: '8跨灵宠竞武',
    comparative: { title: '位面情况', subjectLabel: '位面', emptyText: '暂无位面榜数据' },
    updateSuccess: '已更新灵宠竞武资源、任务与榜单', updateError: '更新失败',
  },
}
type ActivityType = keyof typeof activities
type Rankings = { personal: FanxiuExchangeRankingPage; plane: FanxiuExchangeRankingPage }
type MarriageDetails = Rankings & { kind: 'marriage'; tasks: FanxiuYuandingSanshengTaskMilestone[] }
type PetDetails = Rankings & {
  kind: 'pet'
  tasks: FanxiuLingchongJingwuTaskSnapshot
  resources: FanxiuLingchongJingwuResourceSnapshot
}

async function readDetails(type: ActivityType, id: string): Promise<MarriageDetails | PetDetails> {
  const personal = getFanxiuExchangeActivityRankings(type, id, 1, 100, 'personal')
  const plane = getFanxiuExchangeActivityRankings(type, id, 1, 100, 'plane')
  if (type === 'yuanding-sansheng') {
    const [personalResult, planeResult, tasks] = await Promise.all([personal, plane, getFanxiuYuandingSanshengTasks(id)])
    return { kind: 'marriage', personal: personalResult, plane: planeResult, tasks: tasks.items }
  }
  const [personalResult, planeResult, tasks, resources] = await Promise.all([
    personal, plane, getFanxiuLingchongJingwuTasks(id), getFanxiuLingchongJingwuResources(id),
  ])
  return { kind: 'pet', personal: personalResult, plane: planeResult, tasks, resources }
}

function MarriageTasks({ details }: { details?: MarriageDetails }) {
  const tasks = details?.tasks ?? []
  const score = details?.personal.items.find(row => row.is_self)?.score ?? 0
  const next = tasks.find(row => row.target > score)
  return <section className="marriage-ranking-tasks">
    <header className="grouped-ranking-heading">
      <h3>评分任务</h3>
      <span>当前 {formatNumber(score)}
        {next ? ` ，距下一档还差 ${formatNumber(next.target - score)}` : ' ，已达到全部档位'}
      </span>
    </header>
    <div className="schedule-ranking-scroll">
      <table aria-label="评分任务">
        <thead><tr><th>档次</th><th>累计联姻评分</th><th>天资丹</th><th>标记</th></tr></thead>
        <tbody>
          {tasks.map(row => <tr key={row.task_id} className={row.target <= score ? 'reached' : undefined}>
            <td>{row.order}</td><td>{formatNumber(row.target)}</td>
            <td>{row.talent_pill_count || '—'}</td><td>{row.must_get ? '必拿' : ''}</td>
          </tr>)}
        </tbody>
      </table>
    </div>
  </section>
}

const aptitudeLabels: Record<number, string> = { 1: '攻击', 2: '气血', 3: '灵力', 4: '御兽', 5: '魔兽' }

function aptitudeDescription(row: FanxiuLingchongJingwuResourceItem) {
  return Object.entries(row.aptitude_gain_by_gift_id ?? row.aptitude_gain_by_pet_type)
    .filter(([, count]) => count > 0)
    .map(([id, count]) => `${aptitudeLabels[Number(id)] || `资质${id}`} +${count}`).join('、') || '无资质增量'
}

function PetTasks({ details, resources }: { details?: PetDetails; resources?: FanxiuLingchongJingwuResourceSnapshot }) {
  const tasks = details?.tasks.items ?? []
  const current = Math.max(0, ...tasks.map(row => row.progress))
  return <>
    <section className="pet-ranking-section">
      <header className="grouped-ranking-heading">
        <h3>资源现状</h3>
        <span>饲灵丸 {formatNumber(resources?.total_count || 0)} 个
          {resources?.captured_at && ` ，最后读取 ${formatActivityUpdatedAt(resources.captured_at)}`}
        </span>
      </header>
      {resources && !resources.complete && <div className="activity-milestone-warning pet-ranking-info" role="status">
        {resources.reason || '资源尚未从游戏完整读取'}
      </div>}
      <div className="schedule-ranking-scroll pet-ranking-resources">
        <table aria-label="资源现状">
          <thead><tr><th>资源</th><th>持有</th><th>单个道具的资质分项效果</th></tr></thead>
          <tbody>
            {resources?.items.map(row => <tr key={row.item_id}>
              <td>{row.name}</td><td className="number-cell">{formatNumber(row.count)}</td><td>{aptitudeDescription(row)}</td>
            </tr>)}
          </tbody>
        </table>
      </div>
      <p>实际增加值取决于目标灵兽各项资质的剩余容量。</p>
    </section>
    <section className="pet-ranking-section">
      <header className="grouped-ranking-heading">
        <h3>灵兽任务</h3><span>当前累计资质 {formatNumber(current)}</span>
      </header>
      {details && !details.tasks.complete && <div className="activity-milestone-warning" role="alert">{details.tasks.reason}</div>}
      <TalentPillMilestoneTable rows={tasks} current={current} targetLabel="累计资质"
        perPillLabel="丹均资质" emptyText="尚未读取到本期天资丹任务" />
    </section>
  </>
}

export function GroupedRankingDetails({ type, account, generation }: {
  type: ActivityType
  account: AccountSession
  generation: number
}) {
  const config = activities[type]
  const { user } = useSyncExternalStore(account.subscribe, account.getSnapshot)
  const [snapshot, setSnapshot] = useState<FanxiuExchangeActivitySnapshot | null>(null)
  const [details, setDetails] = useState<MarriageDetails | PetDetails | null>(null)
  const [collectedResources, setCollectedResources] = useState<FanxiuLingchongJingwuResourceSnapshot>()
  const [error, setError] = useState('')
  const [pending, setPending] = useState(true)
  const [requested, setRequested] = useState<{ id: string }>()
  const [collecting, setCollecting] = useState(false)
  const [notice, setNotice] = useState<{ text: string; success: boolean } | null>(null)
  const active = useRef(false)
  const initialSettled = useRef(false)
  const collectionPending = useRef(false)
  const activity = snapshot?.selected_activity
  const canCollect = canEditFanxiuActivity(user) && isActivityCollectibleToday(activity)
  const isPet = type === 'lingchong-jingwu'

  useLayoutEffect(() => {
    active.current = true
    return () => { active.current = false }
  }, [])

  useEffect(() => {
    let cancelled = false
    const current = () => !cancelled && account.getGeneration() === generation
    async function load() {
      let readingSnapshot = true
      try {
        const result = await getFanxiuExchangeActivitySnapshot(type, requested?.id)
        if (!current()) return
        setSnapshot(result)
        const id = result.selected_activity?.id
        if (!id) {
          setError(`暂无${config.emptyName}活动实例`)
          return
        }
        readingSnapshot = false
        const data = await readDetails(type, id)
        if (current()) setDetails(data)
      } catch (cause) {
        if (current()) setError(rankingError(cause, `读取${config.label}${readingSnapshot ? '活动' : '数据'}失败`))
      } finally {
        if (current()) setPending(false)
      }
    }
    void load()
    return () => { cancelled = true }
  }, [account, generation, type, requested, config])

  useEffect(() => {
    if (!notice) return
    const timeout = window.setTimeout(() => setNotice(null), 3000)
    return () => window.clearTimeout(timeout)
  }, [notice])

  async function collect(feedback: boolean) {
    const current = () => active.current && account.getGeneration() === generation
    if (!activity || !current() || collectionPending.current ||
      !canEditFanxiuActivity(account.getSnapshot().user) || !isActivityCollectibleToday(activity)) return
    collectionPending.current = true
    setCollecting(true)
    if (feedback) setNotice(null)
    try {
      const [updated, resources] = await Promise.all([
        collectFanxiuExchangeActivity(type, activity.id),
        isPet ? collectFanxiuLingchongJingwuResources(activity.id) : undefined,
      ])
      if (!current()) return
      setSnapshot(previous => previous ? { ...previous, selected_activity: updated } : previous)
      setCollectedResources(resources)
      try {
        const result = await readDetails(type, activity.id)
        if (!current()) return
        setDetails(result)
        setCollectedResources(undefined)
        setError('')
      } catch (cause) {
        if (current()) setError(rankingError(cause, `读取${config.label}数据失败`))
      }
      if (feedback && current()) setNotice({ success: true, text: config.updateSuccess })
    } catch (cause) {
      if (feedback && current()) setNotice({ success: false, text: rankingError(cause, config.updateError) })
    } finally {
      collectionPending.current = false
      if (current()) setCollecting(false)
    }
  }

  useEffect(() => {
    if (pending || initialSettled.current) return
    initialSettled.current = true
    const stamps = details?.kind === 'pet'
      ? [details.resources.captured_at, details.personal.last_captured_at, details.plane.last_captured_at]
      : isPet ? [undefined] : undefined
    if (!requested && canCollect && shouldAutoCollectActivity(activity, stamps)) void collect(false)
  })

  const petDetails = details?.kind === 'pet' ? details : undefined
  return <div className={`grouped-ranking ${isPet ? 'pet-ranking' : 'marriage-ranking'}`}>
    <ActivityToolbar activities={snapshot?.activities ?? []} value={(pending && requested?.id) || activity?.id || ''}
      onSelect={id => {
        setPending(true)
        setRequested({ id })
        setError('')
        setDetails(null)
        setCollectedResources(undefined)
      }}
      collection={canCollect ? { pending: collecting, disabled: pending, onCollect: () => { void collect(true) } } : undefined} />
    <div className="grouped-ranking-content" aria-busy={pending}>
      {error && <div className="activity-milestone-warning" role="alert">{error}</div>}
      {notice && <div className={`activity-milestone-notice${notice.success ? ' success' : ''}`}
        role={notice.success ? 'status' : 'alert'}>{notice.text}</div>}
      {activity && <>
        {isPet ? <PetTasks details={petDetails} resources={collectedResources ?? petDetails?.resources} />
          : <MarriageTasks details={details?.kind === 'marriage' ? details : undefined} />}
        <RankingResults rows={details?.personal.items ?? []} capturedAt={details?.personal.last_captured_at}
          planeRows={details?.plane.items ?? []} planeCapturedAt={details?.plane.last_captured_at}
          scoreLabel={config.score} rewardRatioLabel={config.ratio} comparative={config.comparative}
          emptyText={isPet ? undefined : '尚未参与或个人榜尚未加载'} />
      </>}
      {pending && <div className="activity-milestone-loading" role="status" aria-label="正在读取活动">
        <span className="fanxiu-activity-spinner" aria-hidden="true" />
      </div>}
    </div>
  </div>
}

import React, { useState } from 'react'
import RelationshipScatterPlot from '@/components/RelationshipScatterPlot'
import {
  collectFanxiuExchangeActivity, collectFanxiuYaochiFlowerResources, getFanxiuExchangeActivityRankings,
  getFanxiuYaochiFlowerFestivalTasks, getFanxiuYaochiFlowerResources, type FanxiuExchangeActivityDetail,
  type FanxiuYaochiFlowerResourceSnapshot, type FanxiuYaochiFlowerTaskMilestone,
} from '@/api/fanxiu/activities'
import type { AccountSession } from '@/features/account/accountSession'
import { formatChineseCompactNumber as formatNumber } from '@/utils/numberFormat'
import { FanxiuLinkedItemChip } from '../FanxiuLinkedItemChip'
import { formatActivityUpdatedAt } from '../components/activityStatus'
import { TalentPillMilestoneTable } from '../components/TalentPillMilestoneTable'
import { buildTalentPillSeries, projectTalentPillMilestones } from '../components/talentPillMilestones'
import { AnalysisRankingWorkspace, type AnalysisRankingSource, type AnalysisRankings } from '../resource-ranking/AnalysisRankingWorkspace'
import { rankingError } from '../schedule/rankingError'
import { RankingResults } from '../schedule/RankingResults'
import './rankingDetails.css'

const type = 'yaochi-flower-festival'
const storageKey = 'fanxiu-yaochi-flower-resource-sort'
const comparison = { title: '位面排名', subjectLabel: '位面', emptyText: '暂无位面榜数据' }
const columns = [
  ['name', '赠礼资源'], ['count', '持有数量'], ['friendship', '单个友好度'], ['total_friendship', '可提供友好度'],
] as const
type Sort = { key: typeof columns[number][0]; direction: 'asc' | 'desc' }
interface YaochiDetails extends AnalysisRankings { tasks: FanxiuYaochiFlowerTaskMilestone[] }

function readSort(): Sort {
  try {
    const saved = JSON.parse(localStorage.getItem(storageKey) || 'null')
    if (columns.some(([key]) => key === saved?.key) && ['asc', 'desc'].includes(saved?.direction)) return saved
  } catch {
    // A stale preference uses the default business order.
  }
  return { key: 'total_friendship', direction: 'desc' }
}

async function loadRankings(activity: FanxiuExchangeActivityDetail) {
  const [personal, plane] = await Promise.all([
    getFanxiuExchangeActivityRankings(type, activity.id, 1, 100, 'personal'),
    activity.cross_count > 1 ? getFanxiuExchangeActivityRankings(type, activity.id, 1, 100, 'plane') : undefined,
  ])
  return { personal, plane }
}

const source: AnalysisRankingSource<FanxiuYaochiFlowerResourceSnapshot, YaochiDetails> = {
  type, label: '瑶池花会', referenceLabel: '仙花资源', updateMessage: '已从游戏更新榜单与仙花资源',
  loadReference: getFanxiuYaochiFlowerResources,
  async loadDetails(activity) {
    const [rankings, tasks] = await Promise.allSettled([
      loadRankings(activity), getFanxiuYaochiFlowerFestivalTasks(activity.id),
    ])
    return {
      ...(rankings.status === 'fulfilled' ? rankings.value : {}),
      tasks: tasks.status === 'fulfilled' ? tasks.value.items : [],
      error: [
        rankings.status === 'rejected' ? rankingError(rankings.reason, '读取瑶池花会榜单失败') : '',
        tasks.status === 'rejected' ? rankingError(tasks.reason, '读取瑶池花会任务失败') : '',
      ].filter(Boolean).join('；'),
    }
  },
  async collect(activity, details, current) {
    const [updated, reference] = await Promise.all([
      collectFanxiuExchangeActivity(type, activity.id), collectFanxiuYaochiFlowerResources(activity.id),
    ])
    if (!current()) return {}
    const tasks = details?.tasks ?? []
    try {
      return { activity: updated, reference, details: { ...await loadRankings(updated), tasks } }
    } catch (error) {
      return { activity: updated, reference, details: { ...details, tasks, error: rankingError(error, '读取瑶池花会榜单失败') } }
    }
  },
}

function FlowerResources({ resources }: { resources?: FanxiuYaochiFlowerResourceSnapshot }) {
  const [sort, setSort] = useState(readSort)
  const { key, direction } = sort
  const items = (resources?.items ?? []).filter(item => (item.count || 0) > 0).sort((left, right) => {
    const difference = key === 'name' ? left.name.localeCompare(right.name, 'zh-CN') : Number(left[key] || 0) - Number(right[key] || 0)
    return direction === 'asc' ? difference : -difference
  })
  function choose(nextKey: Sort['key']) {
    const next: Sort = { key: nextKey, direction: key === nextKey && direction === 'asc' ? 'desc' : 'asc' }
    setSort(next)
    try { localStorage.setItem(storageKey, JSON.stringify(next)) } catch { /* Keep the current sort if storage is unavailable. */ }
  }
  return <section className="section-block">
    <header className="section-heading">
      <h3>仙花资源</h3>
      <span>储物袋可用 {items.length} 种，基础友好度 {formatNumber(resources?.total_friendship || 0)}
        {resources?.captured_at && ` ，最后读取 ${formatActivityUpdatedAt(resources.captured_at)}`}
      </span>
    </header>
    <div className="table-shell">
      <table className="resource-table" aria-label="仙花资源">
        <thead><tr>{columns.map(([column, label]) => <th key={column} className={column === 'name' ? undefined : 'number-cell'}
          aria-sort={key !== column ? 'none' : direction === 'asc' ? 'ascending' : 'descending'}>
          <button type="button" className={`sort-button${column === 'name' ? '' : ' number-sort-button'}`}
            onClick={() => choose(column)}>{label} <span>{key !== column ? '↕' : direction === 'asc' ? '↑' : '↓'}</span></button>
        </th>)}</tr></thead>
        <tbody>
          {items.map(item => <tr key={item.item_id}>
            <td><FanxiuLinkedItemChip item={{ ...item, id: item.item_id, count: null }} compact /></td>
            <td className="number-cell amount-cell">{formatNumber(item.count || 0)}</td>
            <td className="number-cell">{formatNumber(item.friendship)}</td>
            <td className="number-cell amount-cell">{formatNumber(item.total_friendship || 0)}</td>
          </tr>)}
          {!items.length && <tr><td colSpan={4} className="empty-cell">尚未读取到仙花库存，点击“从游戏更新”读取当前储物袋</td></tr>}
        </tbody>
      </table>
    </div>
  </section>
}

function FlowerTasks({ tasks, current }: { tasks: FanxiuYaochiFlowerTaskMilestone[]; current: number }) {
  const milestones = projectTalentPillMilestones(tasks)
  if (!milestones.length) return null
  return <section className="section-block">
    <div className="task-analysis-row">
      <div className="task-table-block">
        <header className="task-table-heading">
          <h3>仙花任务</h3><span>当前累计友好度 {formatNumber(current)}</span>
        </header>
        <TalentPillMilestoneTable rows={tasks} current={current} targetLabel="累计友好度" perPillLabel="丹均友好度" emptyText="暂无天资丹任务" />
      </div>
      <div className="task-chart-block">
        <div className="chart-note">纵轴：累计天资丹</div>
        <RelationshipScatterPlot className="task-chart" xLabel="友好度" yLabel="累计天资丹"
          xDataMax={milestones[milestones.length - 1].target} series={buildTalentPillSeries(milestones, current)} />
      </div>
    </div>
  </section>
}

export default function YaochiRankingDetails({ account, generation }: { account: AccountSession; generation: number }) {
  return <div className="yaochi-page">
    <AnalysisRankingWorkspace account={account} generation={generation} source={source}>
      {({ activity, reference, details }) => activity && <>
        <FlowerResources resources={reference} />
        <FlowerTasks tasks={details?.tasks ?? []} current={details?.personal?.items.find(row => row.is_self)?.score ?? 0} />
        <RankingResults rows={details?.personal?.items ?? []} capturedAt={details?.personal?.last_captured_at}
          planeRows={activity.cross_count > 1 ? details?.plane?.items ?? [] : undefined} planeCapturedAt={details?.plane?.last_captured_at}
          comparative={comparison} scoreLabel="友好度" rewardRatioLabel="丹均友好度" />
      </>}
    </AnalysisRankingWorkspace>
  </div>
}

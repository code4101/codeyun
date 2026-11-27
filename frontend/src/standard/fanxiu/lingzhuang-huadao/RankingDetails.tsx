import React from 'react'
import RelationshipScatterPlot from '@/components/RelationshipScatterPlot'
import {
  collectFanxiuExchangeActivity, collectFanxiuLingzhuangStrengtheningSnapshot, getFanxiuExchangeActivityRankings,
  getFanxiuLingzhuangRelationshipSamples, getFanxiuLingzhuangStrengtheningSnapshot, recordFanxiuLingzhuangRelationshipSample,
  type FanxiuExchangeActivityDetail, type FanxiuLingzhuangStrengtheningSnapshot, type RelationshipDataset,
} from '@/api/fanxiu/activities'
import type { AccountSession } from '@/features/account/accountSession'
import { formatChineseCompactNumber } from '@/utils/numberFormat'
import { formatActivityUpdatedAt } from '../components/activityStatus'
import { AnalysisRankingWorkspace, type AnalysisRankingSource, type AnalysisRankings } from '../resource-ranking/AnalysisRankingWorkspace'
import { rankingError } from '../schedule/rankingError'
import { RankingResults } from '../schedule/RankingResults'
import { projectStrengtheningAnalysis } from './strengtheningAnalysis'
import './rankingDetails.css'

const type = 'lingzhuang-huadao'
const comparison = { title: '位面排名', subjectLabel: '位面', emptyText: '尚未加载位面榜运行态数据' }
interface LingzhuangDetails extends AnalysisRankings { relationship?: RelationshipDataset }

async function loadRankings(id: string) {
  const [personal, plane] = await Promise.all([
    getFanxiuExchangeActivityRankings(type, id, 1, 100, 'personal'),
    getFanxiuExchangeActivityRankings(type, id, 1, 100, 'plane'),
  ])
  return { personal, plane }
}

const source: AnalysisRankingSource<FanxiuLingzhuangStrengtheningSnapshot, LingzhuangDetails> = {
  type, label: '灵装化道', referenceLabel: '强化现状', updateMessage: '已从游戏更新全部数据',
  loadReference: getFanxiuLingzhuangStrengtheningSnapshot,
  freshness: (activity, strengthening) => [activity.captured_at, strengthening?.captured_at],
  async loadDetails(activity) {
    const [rankings, samples] = await Promise.allSettled([loadRankings(activity.id), getFanxiuLingzhuangRelationshipSamples(activity.id)])
    return {
      ...(rankings.status === 'fulfilled' ? rankings.value : {}),
      relationship: samples.status === 'fulfilled' ? samples.value : undefined,
      error: [
        rankings.status === 'rejected' ? rankingError(rankings.reason, '读取灵装化道榜单失败') : '',
        samples.status === 'rejected' ? rankingError(samples.reason, '读取关系样本失败') : '',
      ].filter(Boolean).join('；'),
    }
  },
  async collect(activity, previous, current) {
    const failures: string[] = []
    let updated: FanxiuExchangeActivityDetail | undefined
    let reference: FanxiuLingzhuangStrengtheningSnapshot | undefined
    let details: LingzhuangDetails = { ...previous, error: '' }
    try {
      updated = await collectFanxiuExchangeActivity(type, activity.id)
    } catch (error) {
      failures.push(`榜单：${rankingError(error, '更新失败')}`)
    }
    if (!current()) return {}
    if (updated) {
      try {
        details = { ...details, ...await loadRankings(activity.id) }
      } catch (error) {
        details.error = rankingError(error, '读取灵装化道榜单失败')
      }
    }
    if (!current()) return {}
    try {
      reference = await collectFanxiuLingzhuangStrengtheningSnapshot(activity.id)
      if (!reference.complete) failures.push('强化现状：部分数据未加载，已保留原读取时间')
    } catch (error) {
      failures.push(`强化现状：${rankingError(error, '更新失败')}`)
    }
    if (!current()) return {}
    if (updated && reference?.complete) {
      try {
        details.relationship = await recordFanxiuLingzhuangRelationshipSample(activity.id)
      } catch (error) {
        failures.push(`关系样本：${rankingError(error, '记录失败')}`)
      }
    }
    return { activity: updated, reference, details, warning: failures.length ? `部分更新未完成：${failures.join('；')}` : undefined }
  },
}

function formatCount(value?: number | null) {
  return value == null ? '—' : formatChineseCompactNumber(value)
}

function formatLevel(level?: number | null, equipped?: boolean | null) {
  return equipped === false ? '' : level ?? '—'
}

function StrengtheningReference({ snapshot, relationship, loading }: {
  snapshot?: FanxiuLingzhuangStrengtheningSnapshot
  relationship?: RelationshipDataset
  loading: boolean
}) {
  const {
    totalMaterialCount, equipmentRewards, scoreRoundProjections, currentCumulativeScore, equipmentChartSeries, scoreChartSeries,
  } = projectStrengtheningAnalysis(snapshot, relationship)
  return <section className="resource-reference">
    <header className="subsection-heading">
      <h4>强化现状</h4>
      {snapshot?.captured_at && <span>最后更新 {formatActivityUpdatedAt(snapshot.captured_at)}</span>}
    </header>
    <div className="table-shell strengthening-table-shell" aria-busy={loading}>
      <table aria-label="强化现状">
        <thead><tr>
          <th className="number-cell">编号</th><th>部位</th><th>强化原料</th><th className="number-cell">拥有</th>
          <th className="group-heading number-cell">初灵等级</th><th className="group-heading number-cell">洞玄等级</th>
        </tr></thead>
        <tbody>
          {snapshot?.rows.map(({ initial, dongxuan, part }, index) => <tr key={part}>
            <td className="number-cell">{index + 1}</td><td>{part}</td><td>{initial.material_name}</td>
            <td className="number-cell amount-cell">{formatCount(initial.material_count)}</td>
            <td className="number-cell level-cell">{formatLevel(initial.equipment_level, initial.equipped)}</td>
            <td className="number-cell level-cell">{formatLevel(dongxuan.equipment_level, dongxuan.equipped)}</td>
          </tr>)}
        </tbody>
        <tfoot><tr><td colSpan={3} className="total-label">累计</td>
          <td className="number-cell amount-cell">{formatCount(totalMaterialCount)}</td><td></td><td></td>
        </tr></tfoot>
      </table>
    </div>
    {(equipmentRewards.length > 0 || scoreRoundProjections.length > 0) && <div className="task-analyses">
      <div className="task-analysis-row">
        <div className="task-table-block">
          <header className="task-table-heading">
            <h5>装备任务</h5>
            {snapshot?.equipment_current != null && <span>已消耗 {formatCount(snapshot.equipment_current)}</span>}
          </header>
          <div className="table-shell">
            <table aria-label="装备任务">
              <thead><tr>
                {['档次', '预计原料', '天资丹', '丹均原料'].map(label => <th className="number-cell" key={label}>{label}</th>)}
              </tr></thead>
              <tbody>{equipmentRewards.map(row => <tr key={row.task_id}>
                <td className="number-cell">{row.order}</td>
                <td className="number-cell amount-cell">{formatCount(row.target)}</td>
                <td className="number-cell amount-cell">{formatCount(row.talent_pill_count)}</td>
                <td className="number-cell amount-cell">{formatCount(row.costPerTalentPill)}</td>
              </tr>)}</tbody>
            </table>
          </div>
        </div>
        <div className="task-chart-block">
          <div className="chart-note">纵轴：累计天资丹</div>
          <RelationshipScatterPlot className="task-chart" xLabel="玄铁消耗" yLabel="累计天资丹"
            xDataMax={equipmentRewards[equipmentRewards.length - 1]?.target || 0} series={equipmentChartSeries} />
        </div>
      </div>
      <div className="task-analysis-row">
        <div className="task-table-block">
          <header className="task-table-heading">
            <h5>积分任务</h5>
            {currentCumulativeScore != null && <span>当前累计积分 {formatCount(currentCumulativeScore)}</span>}
          </header>
          <div className="table-shell">
            <table aria-label="积分任务">
              <thead><tr>{['轮次', '目标总分', '预计原料'].map(label => <th className="number-cell" key={label}>{label}</th>)}</tr></thead>
              <tbody>{scoreRoundProjections.map(row => <tr key={row.round}
                className={row.round === snapshot?.score_round ? 'is-current-round' : undefined}>
                <td className="number-cell">{row.round}</td><td className="number-cell amount-cell">{formatCount(row.target)}</td>
                <td className="number-cell amount-cell">{row.estimatedMaterial == null ? '—' : `约 ${formatCount(Math.ceil(row.estimatedMaterial))}`}</td>
              </tr>)}</tbody>
            </table>
          </div>
        </div>
        <div className="task-chart-block">
          <div className="chart-note">纵轴：累计灵装积分</div>
          <RelationshipScatterPlot className="task-chart" xLabel="玄铁消耗" yLabel="累计灵装积分"
            xDataMax={scoreRoundProjections[scoreRoundProjections.length - 1]?.estimatedMaterial || 0} series={scoreChartSeries} />
        </div>
      </div>
    </div>}
  </section>
}

export default function LingzhuangRankingDetails({ account, generation }: { account: AccountSession; generation: number }) {
  return <div className="lingzhuang-page">
    <AnalysisRankingWorkspace account={account} generation={generation} source={source}>
      {({ activity, reference, details, readingReference }) => <>
        <StrengtheningReference snapshot={reference} relationship={details?.relationship} loading={readingReference} />
        {activity && <RankingResults rows={details?.personal?.items ?? []} capturedAt={details?.personal?.last_captured_at}
          planeRows={details?.plane?.items ?? []} planeCapturedAt={details?.plane?.last_captured_at}
          scoreLabel="玄铁消耗" rewardRatioLabel="丹均玄铁" comparative={comparison} />}
      </>}
    </AnalysisRankingWorkspace>
  </div>
}

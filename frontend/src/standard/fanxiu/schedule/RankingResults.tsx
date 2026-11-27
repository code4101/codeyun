import React from 'react'
import type { FanxiuExchangeRankingItem } from '@/api/fanxiu/activities'
import { StandardPagination } from '@/components/StandardPagination'
import { formatChineseCompactNumber } from '@/utils/numberFormat'
import { formatActivityUpdatedAt } from '../components/activityStatus'

type RankingRow = FanxiuExchangeRankingItem
type RewardColumn = { itemId: string; label: string }

interface RankingResultsProps {
  rows: readonly RankingRow[]
  capturedAt?: string
  planeRows?: readonly RankingRow[]
  planeCapturedAt?: string
  loading?: boolean
  hideRewards?: boolean
  extraRewardColumns?: readonly RewardColumn[]
  rewardRatioLabel?: string
  scoreLabel?: string
  tableLabel?: string
  emptyText?: string
  activityHeading?: boolean
  comparative?: { title: string; subjectLabel: string; emptyText: string }
  pagination?: { page: number; pageSize: number; total: number; onPageChange: (page: number) => void }
}

function rewardRank(row: RankingRow) {
  if (row.reward_rank_start == null) return row.is_last_player ? '末位' : ''
  if (row.reward_rank_start === row.reward_rank_end) return row.reward_rank_start
  return `${row.reward_rank_start}–${row.reward_rank_end}`
}

function PersonalRankingTable({ rows, hideRewards, extraRewardColumns = [], rewardRatioLabel = '积分/天资丹',
  emptyText = '暂无个人榜数据', scoreLabel = '积分', tableLabel = '个人榜' }: RankingResultsProps) {
  return <table aria-label={tableLabel}>
    <thead><tr>
      {!hideRewards && <>
        <th scope="col">奖励档位</th>
        {extraRewardColumns.map(column => <th scope="col" className="number-cell" key={column.itemId}>{column.label}</th>)}
        <th scope="col" className="number-cell">天资丹</th>
      </>}
      <th scope="col">排名</th><th scope="col">角色</th>
      <th scope="col" className="number-cell">{scoreLabel}</th>
      {!hideRewards && <th scope="col" className="number-cell">{rewardRatioLabel}</th>}
      <th scope="col">区服</th><th scope="col">宗门</th>
    </tr></thead>
    <tbody>
      {!rows.length && <tr><td className="empty-cell" colSpan={hideRewards ? 5 : 8 + extraRewardColumns.length}>{emptyText}</td></tr>}
      {rows.map(row => <tr key={row.id} className={row.is_self ? 'is-self' : undefined}>
        {!hideRewards && <>
          <td>{rewardRank(row)}</td>
          {extraRewardColumns.map(column => <td className="number-cell" key={column.itemId}>{row.reward_counts?.[column.itemId] ?? '—'}</td>)}
          <td className="number-cell">{row.talent_pill_count ?? '—'}</td>
        </>}
        <td>{row.is_self && row.rank <= 0 ? '未上榜' : row.rank}</td>
        <td>{row.has_player ? row.name : '—'}</td>
        <td className="number-cell">{row.has_player ? formatChineseCompactNumber(row.score) : '—'}</td>
        {!hideRewards && <td className="number-cell">
          {row.score_per_talent_pill == null ? '—' : formatChineseCompactNumber(row.score_per_talent_pill)}
        </td>}
        <td>{row.has_player ? row.server_name || '—' : '—'}</td>
        <td>{row.has_player ? row.club_name || '—' : '—'}</td>
      </tr>)}
    </tbody>
  </table>
}

function PlaneRankingTable({ rows, title = '位面排名', subjectLabel = '位面', emptyText = '暂无位面榜数据', scoreLabel = '积分' }: {
  rows: readonly RankingRow[]
  scoreLabel?: string
} & Partial<NonNullable<RankingResultsProps['comparative']>>) {
  return <table aria-label={title}>
    <thead><tr><th scope="col">排名</th><th scope="col">{subjectLabel}</th><th scope="col" className="number-cell">{scoreLabel}</th></tr></thead>
    <tbody>
      {!rows.length && <tr><td className="empty-cell" colSpan={3}>{emptyText}</td></tr>}
      {rows.map(row => <tr key={row.id} className={row.is_self ? 'is-self' : undefined}>
        <td>{row.rank}</td>
        <td>{row.server_name || row.subject?.server_name || row.name || row.subject?.name || '—'}</td>
        <td className="number-cell">{formatChineseCompactNumber(row.score)}</td>
      </tr>)}
    </tbody>
  </table>
}

export function RankingResults(props: RankingResultsProps) {
  const { capturedAt, loading, pagination, planeRows, planeCapturedAt, comparative, activityHeading } = props
  const MainHeading = comparative || activityHeading ? 'h3' : 'h4'
  const ComparativeHeading = comparative ? 'h4' : 'h5'
  return <section className="schedule-ranking-results" aria-busy={loading}>
    <header>
      <MainHeading>榜单情况</MainHeading>
      {capturedAt && <span>{formatActivityUpdatedAt(capturedAt)}</span>}
    </header>
    {loading && <p role="status">正在读取榜单…</p>}
    <div className="schedule-ranking-scroll"><PersonalRankingTable {...props} /></div>
    {pagination && pagination.total > pagination.pageSize && <StandardPagination {...pagination}
      showPageSize={false} showFixedPageSize={Boolean(comparative || activityHeading)} disabled={loading} />}
    {planeRows && <>
      <header className="schedule-plane-heading">
        <ComparativeHeading>{comparative?.title ?? '位面排名'}</ComparativeHeading>
        {planeCapturedAt && <span>最后读取 {formatActivityUpdatedAt(planeCapturedAt)}</span>}
      </header>
      <div className="schedule-ranking-scroll"><PlaneRankingTable rows={planeRows} scoreLabel={props.scoreLabel} {...comparative} /></div>
    </>}
  </section>
}

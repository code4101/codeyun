import React from 'react'
import { formatChineseCompactNumber as formatNumber } from '@/utils/numberFormat'
import { projectTalentPillMilestones, type TalentPillMilestone } from './talentPillMilestones'

export function TalentPillMilestoneTable({ rows, current, targetLabel, perPillLabel, emptyText }: {
  rows: TalentPillMilestone[]
  current: number
  targetLabel: string
  perPillLabel: string
  emptyText: string
}) {
  const milestones = projectTalentPillMilestones(rows)
  return <div className="schedule-ranking-scroll">
    <table aria-label={targetLabel}>
      <thead><tr>
        {['档次', targetLabel, '天资丹', perPillLabel].map(label => <th key={label} className="number-cell">{label}</th>)}
      </tr></thead>
      <tbody>
        {milestones.map(row => <tr key={row.task_id} className={row.target <= current ? 'is-self' : undefined}>
          <td className="number-cell">{row.order}</td>
          <td className="number-cell">{formatNumber(row.target)}</td>
          <td className="number-cell">{formatNumber(row.talent_pill_count)}</td>
          <td className="number-cell">{formatNumber(row.costPerTalentPill)}</td>
        </tr>)}
        {!milestones.length && <tr><td colSpan={4} className="empty-cell">{emptyText}</td></tr>}
      </tbody>
    </table>
  </div>
}

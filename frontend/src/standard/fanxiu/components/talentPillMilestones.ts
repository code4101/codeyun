export interface TalentPillMilestone {
  task_id: number
  order: number
  target: number
  talent_pill_count: number
}

export function projectTalentPillMilestones<T extends TalentPillMilestone>(rows: T[]) {
  let cumulativeTalentPills = 0
  return rows
    .filter(row => row.talent_pill_count > 0)
    .map(row => {
      cumulativeTalentPills += row.talent_pill_count
      return {
        ...row,
        cumulativeTalentPills,
        costPerTalentPill: row.target / cumulativeTalentPills,
      }
    })
}

export function buildTalentPillSeries(rows: ReturnType<typeof projectTalentPillMilestones>, current: number) {
  const reached = rows.filter(row => row.target <= current)
  const keyPoints = reached.map(row => ({ x: row.target, y: row.cumulativeTalentPills }))
  const observed = [{ x: 0, y: 0 }, ...keyPoints]
  const earned = reached.reduce((total, row) => total + row.talent_pill_count, 0)
  if (current > observed[observed.length - 1].x) observed.push({ x: current, y: earned })
  return [{
    label: '累计天资丹',
    color: '#409eff',
    observed,
    keyPoints,
    currentPoint: current > 0 ? { x: current, y: earned, label: '当前' } : undefined,
    projected: rows.filter(row => row.target > current).map(row => ({ x: row.target, y: row.cumulativeTalentPills })),
  }]
}

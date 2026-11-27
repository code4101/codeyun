import type { FanxiuLingzhuangStrengtheningSnapshot, RelationshipDataset } from '@/api/fanxiu/activities'
import { estimateXForY } from '@/utils/relationshipAnalysis'
import { buildTalentPillSeries, projectTalentPillMilestones } from '../components/talentPillMilestones'

function uniqueChartPoints(points: Array<{ x: number; y: number; label?: string }>) {
  const unique = new Map<string, { x: number; y: number; label?: string }>()
  for (const point of points) {
    const key = `${point.x}:${point.y}`
    const previous = unique.get(key)
    unique.set(key, point.label || !previous ? point : previous)
  }
  return [...unique.values()].sort((left, right) => left.x - right.x)
}

function actualThresholdPoint(
  points: Array<{ x: number; y: number }>,
  targetY: number,
  label: string,
) {
  const sorted = [{ x: 0, y: 0 }, ...points].sort((left, right) => left.x - right.x)
  for (let index = 1; index < sorted.length; index += 1) {
    const previous = sorted[index - 1]
    const current = sorted[index]
    if (current.y < targetY || previous.y > targetY) continue
    if (current.y === previous.y) return { x: current.x, y: targetY, label }
    const ratio = (targetY - previous.y) / (current.y - previous.y)
    return {
      x: previous.x + (current.x - previous.x) * ratio,
      y: targetY,
      label,
    }
  }
  return null
}

export function projectStrengtheningAnalysis(strengthening?: FanxiuLingzhuangStrengtheningSnapshot,
  relationship?: RelationshipDataset) {
  const rows = strengthening?.rows ?? []
  const totalMaterialCount = rows.length && rows.every(row => row.initial.material_count != null)
    ? rows.reduce((total, row) => total + (row.initial.material_count ?? 0), 0) : null
  const equipmentRewards = projectTalentPillMilestones(strengthening?.equipment_tasks ?? [])
  const taskScorePoints = (relationship?.samples ?? [])
    .map(point => ({ x: point.x, y: point.values.task_score }))
    .filter(point => Number.isFinite(point.y))
  let cumulativeScore = 0
  const scoreRoundProjections = (strengthening?.score_rounds ?? []).map(round => {
    cumulativeScore += round.target
    return { ...round, cumulativeScore, estimatedMaterial: estimateXForY(taskScorePoints, cumulativeScore) }
  })
  const currentRound = strengthening?.score_round || 1
  const completedScore = (strengthening?.score_rounds ?? []).filter(round => round.round < currentRound)
    .reduce((total, round) => total + round.target, 0)
  const currentCumulativeScore = strengthening?.score_current == null ? null : completedScore + strengthening.score_current
  const currentPoint = taskScorePoints.reduce<null | { x: number; y: number }>(
    (latest, point) => latest == null || point.x > latest.x ? point : latest, null,
  )
  const achievedRoundPoints = scoreRoundProjections
    .filter(round => currentPoint != null && round.cumulativeScore <= currentPoint.y)
    .map(round => actualThresholdPoint(taskScorePoints, round.cumulativeScore, `第${round.round}轮`))
    .filter(point => point != null)
  const projected = scoreRoundProjections.flatMap(round =>
    round.estimatedMaterial != null && round.cumulativeScore > (currentPoint?.y || 0)
      ? [{ x: Math.ceil(round.estimatedMaterial), y: round.cumulativeScore, label: `第${round.round}轮` }] : [],
  )
  return {
    totalMaterialCount, equipmentRewards, scoreRoundProjections, currentCumulativeScore,
    equipmentChartSeries: buildTalentPillSeries(equipmentRewards, strengthening?.equipment_current || 0),
    scoreChartSeries: [{
      label: '玄铁消耗',
      color: '#e6a23c',
      observed: [{ x: 0, y: 0 }, ...taskScorePoints],
      keyPoints: uniqueChartPoints(achievedRoundPoints),
      currentPoint: currentPoint ? { ...currentPoint, label: '当前' } : undefined,
      projected,
      showProjectedLabels: true,
    }],
  }
}

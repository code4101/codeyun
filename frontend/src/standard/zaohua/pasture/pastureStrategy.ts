export interface StrategyInput {
  plots: Array<{ index: number; coefficient: number }>
  targets: Array<{ row: number; herbId: number; demand: number; grade: string }>
}

export interface PlantingPlan {
  herbByCell: Map<number, number>
  ratios: Map<number, number>
  daysPerUnit: number
}

type State = { capacities: number[]; assignments: number[] }

// Each state retains an assignment to reconstruct the exact layout; bound worker memory for large strategies.
export class PlantingSearchLimit extends Error {}
const maxLayerStates = 200_000

function plantingDays(grade: string) {
  return grade.includes('下品') ? 10 : grade.includes('中品') ? 20 : grade.includes('上品') ? 30 : 40
}

/** For equal capacities only the first arrangement matters to the original rate and waste order. */
export function calculateStrategy({ plots, targets }: StrategyInput): PlantingPlan | null {
  if (!targets.length || plots.length < targets.length) return null
  const weights = targets.map(row => row.demand * plantingDays(row.grade))
  const initial = targets.map(() => 0)
  let states = new Map<string, State>([[initial.join(','), { capacities: initial, assignments: [] }]])
  for (const { coefficient } of plots) {
    const next = new Map<string, State>()
    for (const state of states.values()) {
      for (const [index] of targets.entries()) {
        const capacities = [...state.capacities]
        capacities[index] = (capacities[index] ?? 0) + coefficient
        const key = capacities.join(',')
        if (next.has(key)) continue
        if (next.size >= maxLayerStates) throw new PlantingSearchLimit()
        next.set(key, { capacities, assignments: [...state.assignments, index] })
      }
    }
    states = next
  }

  let best: (State & { rate: number; waste: number }) | undefined
  for (const state of states.values()) {
    if (state.capacities.some(value => value <= 0)) continue
    const rate = Math.min(...state.capacities.map((value, index) => value / weights[index]!))
    const waste = state.capacities.reduce((sum, value, index) => sum + value - rate * weights[index]!, 0)
    if (!best || rate > best.rate + 1e-9 || (Math.abs(rate - best.rate) < 1e-9 && waste < best.waste)) best = { ...state, rate, waste }
  }
  if (!best) return null
  const { assignments, capacities, rate } = best
  return {
    herbByCell: new Map(plots.map((cell, index) => [cell.index, targets[assignments[index]!]!.herbId])),
    ratios: new Map(targets.map((row, index) => [row.row, capacities[index]! / weights[index]! / rate])),
    daysPerUnit: 1 / rate,
  }
}

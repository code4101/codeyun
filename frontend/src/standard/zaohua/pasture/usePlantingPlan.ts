import { useEffect, useMemo, useState } from 'react'
import type { ZaohuaHerb, ZaohuaPastureSolution } from '@/api/zaohua'
import type { StrategyRow } from './pastureState'
import type { PlantingPlan, StrategyInput } from './pastureStrategy'

type Computed = { input: StrategyInput; plan: PlantingPlan | null; error: string }

export function usePlantingPlan(solution: ZaohuaPastureSolution | null, rows: StrategyRow[], herbs: ZaohuaHerb[]) {
  const input = useMemo<StrategyInput | null>(() => {
    if (!solution || !rows.length || !herbs.length) return null
    const available = new Set(herbs.map(herb => herb.item_id))
    const targets = rows.flatMap((row, index) => row.herbId && row.demand > 0 && available.has(row.herbId)
      ? [{ row: index, herbId: row.herbId, grade: row.grade, demand: row.demand }] : [])
    const plots = solution.cells.filter(cell => cell.kind === 'plot')
      .map(cell => ({ index: cell.index, coefficient: Math.max(1, Number(cell.coefficient) || 1) }))
    return targets.length && plots.length >= targets.length ? { targets, plots } : null
  }, [solution, rows, herbs])
  const [computed, setComputed] = useState<Computed | null>(null)

  useEffect(() => {
    if (!input) return
    let worker: Worker
    try {
      worker = new Worker(new URL('./strategy.worker.ts', import.meta.url), { type: 'module' })
    } catch {
      setComputed({ input, plan: null, error: '无法启动种植分配计算。' })
      return
    }
    worker.onmessage = (event: MessageEvent<{ plan: PlantingPlan | null; error: string }>) => {
      setComputed({ input, ...event.data })
      worker.terminate()
    }
    worker.onerror = () => {
      setComputed({ input, plan: null, error: '种植分配计算失败。' })
      worker.terminate()
    }
    worker.postMessage(input)
    return () => {
      worker.onmessage = null
      worker.onerror = null
      worker.terminate()
    }
  }, [input])

  const current = computed?.input === input ? computed : null
  return { plan: current?.plan ?? null, pending: Boolean(input && !current), error: current?.error ?? '' }
}

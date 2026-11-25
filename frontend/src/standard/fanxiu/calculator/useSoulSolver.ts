import { useCallback, useLayoutEffect, useRef, useState } from 'react'
import type { SoulLayout } from './soulLayout'
import type { SoulSolution } from './solveSoulLayout'

export function useSoulSolver() {
  const worker = useRef<Worker | null>(null)
  const [solution, setSolution] = useState<SoulSolution | null>(null)
  const [calculating, setCalculating] = useState(false)
  const [error, setError] = useState('')

  const terminate = useCallback(() => {
    worker.current?.terminate()
    worker.current = null
  }, [])
  useLayoutEffect(() => terminate, [terminate])

  const clear = useCallback(() => {
    terminate()
    setSolution(null)
    setCalculating(false)
    setError('')
  }, [terminate])

  const solve = useCallback((layout: SoulLayout) => {
    clear()
    try {
      const next = new Worker(new URL('./soulLayout.worker.ts', import.meta.url), { type: 'module' })
      worker.current = next
      setCalculating(true)
      next.onmessage = ({ data }: MessageEvent<{ solution?: SoulSolution | null; error?: string }>) => {
        if (worker.current !== next) return
        terminate()
        setCalculating(false)
        setSolution(data.solution ?? null)
        setError(data.error ?? (data.solution == null ? '请添加有效数据' : ''))
      }
      next.onerror = () => {
        if (worker.current !== next) return
        terminate()
        setCalculating(false)
        setError('计算出错')
      }
      next.postMessage(layout)
    } catch {
      terminate()
      setCalculating(false)
      setError('计算出错')
    }
  }, [clear, terminate])
  return { solve, clear, solution, calculating, error }
}

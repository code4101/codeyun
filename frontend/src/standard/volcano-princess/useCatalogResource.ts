import { useEffect, useState } from 'react'
import { errorMessage } from '@/api/httpErrors'

type Request<T> = (signal: AbortSignal) => Promise<T>
type Result<T> = { data: T; error: '' } | { data: null; error: string }

export function useCatalogResource<T>(request: Request<T> | null) {
  const [attempt, setAttempt] = useState(0)
  const [loaded, setLoaded] = useState<{ request: Request<T>; attempt: number; result: Result<T> } | null>(null)

  useEffect(() => {
    if (!request) return
    const controller = new AbortController()
    const complete = (result: Result<T>) => {
      if (!controller.signal.aborted) setLoaded({ request, attempt, result })
    }
    void request(controller.signal).then(data => complete({ data, error: '' }), error => complete({ data: null, error: errorMessage(error) }))
    return () => controller.abort()
  }, [request, attempt])

  const result = loaded?.request === request && loaded.attempt === attempt ? loaded.result : null
  return { data: result?.data ?? null, error: result?.error ?? '', loading: Boolean(request && !result), retry: () => setAttempt(value => value + 1) }
}

import React, { useEffect, useState } from 'react'
import { errorMessage } from '@/api/httpErrors'
import type { ReactRouteServices } from '@/router/reactRoute'
import type { PaperDetail } from './route'

interface Props {
  paper: PaperDetail
  services: ReactRouteServices
}

export function PaperReadingHost({ paper, services }: Props) {
  const [Workspace, setWorkspace] = useState<React.ComponentType<Props>>()
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let active = true
    setError('')
    void import('./PaperReadingWorkspace').then(module => {
      if (active) setWorkspace(() => module.default)
    }).catch(cause => { if (active) setError(errorMessage(cause)) })
    return () => { active = false }
  }, [attempt])

  if (error) return <p role="alert">加载阅读器失败：{error} <button type="button" onClick={() => setAttempt(value => value + 1)}>重试</button></p>
  if (!Workspace) return <p role="status">正在加载阅读器…</p>
  return <Workspace paper={paper} services={services} />
}

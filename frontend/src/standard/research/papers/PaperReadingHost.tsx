import React, { useEffect, useRef, useState } from 'react'
import { errorMessage } from '@/api/httpErrors'
import type { ReactRouteServices } from '@/router/reactRoute'
import type { PaperDetail } from './route'
import styles from './papers.module.css'

interface Props {
  paper: PaperDetail
  reference: number | null
  services: ReactRouteServices
}

export function PaperReadingHost({ paper, reference, services }: Props) {
  const host = useRef<HTMLDivElement>(null)
  const latestServices = useRef(services)
  latestServices.current = services
  const [error, setError] = useState('')
  const [ready, setReady] = useState(false)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const element = host.current
    if (!element) return
    const request = new AbortController()
    let unmount: (() => void) | undefined
    setError('')
    setReady(false)
    void import('./mountPaperReading').then(async ({ mountPaperReading }) => {
      request.signal.throwIfAborted()
      unmount = await mountPaperReading(element, paper, reference, latestServices.current, request.signal)
      if (request.signal.aborted) unmount()
      else setReady(true)
    }).catch(error => { if (!request.signal.aborted) setError(errorMessage(error)) })
    return () => {
      request.abort()
      unmount?.()
    }
  }, [paper, reference, services.route.fullPath, attempt])

  return <>
    {error ? <p role="alert">加载阅读器失败：{error} <button onClick={() => setAttempt(value => value + 1)}>重试</button></p>
      : !ready && <p role="status">正在加载阅读器…</p>}
    <div className={styles.reading} ref={host} hidden={Boolean(error)} />
  </>
}

import React, { useEffect, useState, useSyncExternalStore } from 'react'
import { loadDigitalFootprint, type FootprintReport } from '@/api/digitalFootprint'
import { errorMessage } from '@/api/httpErrors'
import type { ReactRouteServices } from '@/router/reactRoute'
import { ReportBody } from './ReportBody'
import styles from './footprint.module.css'

export default function DigitalFootprint({ account }: ReactRouteServices) {
  useSyncExternalStore(account.subscribe, account.getSnapshot)
  return <FootprintPage key={account.getGeneration()} />
}

function FootprintPage() {
  const [result, setResult] = useState<{ report: FootprintReport } | { error: string } | null>(null)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const request = new AbortController()
    void loadDigitalFootprint(request.signal).then(report => {
      if (!request.signal.aborted) setResult({ report })
    }, error => {
      if (!request.signal.aborted) setResult({ error: errorMessage(error) })
    })
    return () => request.abort()
  }, [attempt])

  return <section className={styles.page} aria-labelledby="footprint-title">
    <header className={styles.head}>
      <h1 id="footprint-title">数字足迹自查</h1>
      <p>按来源整理公开信息的自查记录、履历线索和采集结果。</p>
    </header>
    {!result ? <p role="status">正在读取自查报告…</p>
      : 'error' in result ? <div>
        <p className={styles.error} role="alert">{result.error}</p>
        <button type="button" className={styles.retry} onClick={() => { setResult(null); setAttempt(previous => previous + 1) }}>重试</button>
      </div>
      : <ReportBody report={result.report} />}
  </section>
}

import React, { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { errorMessage } from '@/api/httpErrors'
import { fetchClusterServiceSummary, resetClusterOcrService, type CodeYunServiceStatus } from '@/api/services'
import { ServiceDocs } from './ServiceDocs'

const pollInterval = 5_000
const stateLabels: Record<string, string> = { cold: '冷启动', idle: '已加载', running: '运行中' }

function ocrMetrics(service: CodeYunServiceStatus) {
  const idleSeconds = service.active_instance_count > 0 ? service.idle_timeout_seconds
    : Math.ceil(service.idle_remaining_seconds ?? service.idle_timeout_seconds)
  return [
    ['运行设备', `${service.device} · ${service.lang}`],
    ['实例', `${service.instance_count} / ${service.max_instances}`],
    ['并发', service.active_instance_count],
    ['空闲释放', service.loaded ? `${idleSeconds}s` : '未加载'],
    ['调用', service.call_count],
    ['错误', service.error_count],
  ] as const
}

export function OcrService({ entryId, isAdmin }: { entryId: string; isAdmin: boolean }) {
  const [service, setService] = useState<CodeYunServiceStatus | null>()
  const [readError, setReadError] = useState('')
  const [resetError, setResetError] = useState('')
  const [resetting, setResetting] = useState(false)
  const [readAttempt, setReadAttempt] = useState(0)
  const [docsOpen, setDocsOpen] = useState(false)
  const reset = useRef<AbortController | null>(null)

  useLayoutEffect(() => () => reset.current?.abort(), [])
  useEffect(() => {
    const controller = new AbortController()
    let timer: number | undefined
    async function read() {
      try {
        const result = await fetchClusterServiceSummary(entryId, { keys: ['ocr'] }, controller.signal)
        if (controller.signal.aborted) return
        setService(result.services.find(item => item.key === 'ocr') ?? null)
        setReadError('')
      } catch (error) {
        if (!controller.signal.aborted) setReadError(errorMessage(error))
      } finally {
        if (!controller.signal.aborted) timer = window.setTimeout(read, pollInterval)
      }
    }
    void read()
    return () => {
      controller.abort()
      window.clearTimeout(timer)
    }
  }, [entryId, readAttempt])

  async function releaseOcr() {
    if (!isAdmin || reset.current || !window.confirm('将释放当前空闲 OCR 实例，正在执行的请求会完成后再释放。')) return
    const controller = new AbortController()
    reset.current = controller
    setResetting(true)
    setResetError('')
    try {
      const result = await resetClusterOcrService(entryId, controller.signal)
      if (!controller.signal.aborted) {
        setService(result.service)
        setReadAttempt(value => value + 1)
      }
    } catch (error) {
      if (!controller.signal.aborted) setResetError(errorMessage(error))
    } finally {
      reset.current = null
      if (!controller.signal.aborted) setResetting(false)
    }
  }

  return <section className="services-panel">
    <header className="services-heading">
      <div className="services-actions"><h2>OCR</h2>
        {service && <span className="services-state" data-state={service.state}>{stateLabels[service.state] ?? '未知'}</span>}
      </div>
      <button type="button" onClick={() => setDocsOpen(true)}>使用文档</button>
    </header>
    {readError && <p role="alert">{readError}{' '}
      <button type="button" onClick={() => setReadAttempt(value => value + 1)}>重试读取</button>
    </p>}
    {service ? <dl className="services-metrics">
      {ocrMetrics(service).map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
    </dl> : !readError && <p role="status">{service === undefined ? '正在读取服务状态' : '暂无 OCR 状态'}</p>}
    {service?.last_error && <p className="services-error">{service.last_error}</p>}
    {resetError && <p role="alert">{resetError}</p>}
    <button type="button" disabled={!isAdmin || resetting} onClick={() => void releaseOcr()}>
      {resetting ? '正在释放' : '释放 OCR'}
    </button>
    {docsOpen && <ServiceDocs entryId={entryId} onClose={() => setDocsOpen(false)} />}
  </section>
}

import React, { useEffect, useId, useRef, useState, useSyncExternalStore, type KeyboardEvent } from 'react'
import { createPortal } from 'react-dom'
import type { FreebillDataset } from '@/api/freebill'
import type { ReactRouteServices } from '@/router/reactRoute'
import { FreebillTrendPanel } from './FreebillTrendPanel'
import type { FreebillTrendSurface } from './mountFreebillWorkspace'
import './freebill.css'

const datasets = [
  { key: 'demo', label: '官方示例数据', description: '独立编造的示例账单，可自由修改、导入和测试，随时重置。' },
  { key: 'personal', label: '个人真实数据', description: '查看和管理个人账单；没有账单时，可导入数据或切换到官方示例体验。' },
] as const

function DatasetWorkspace({ dataset, services }: { dataset: FreebillDataset; services: ReactRouteServices }) {
  const host = useRef<HTMLDivElement>(null)
  const latestServices = useRef(services)
  latestServices.current = services
  const [trend, setTrend] = useState<FreebillTrendSurface | null>(null)
  const [loadState, setLoadState] = useState<'loading' | 'ready' | 'failed'>('loading')
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    let dispose: (() => void) | undefined
    void import('./mountFreebillWorkspace').then(async ({ mountFreebillWorkspace }) => {
      if (controller.signal.aborted || !host.current) return
      const unmount = await mountFreebillWorkspace(host.current, dataset, latestServices.current, controller.signal, next => {
        if (!controller.signal.aborted) setTrend(next)
      })
      if (controller.signal.aborted) { unmount(); return }
      dispose = unmount
      setLoadState('ready')
    }).catch(() => {
      if (!controller.signal.aborted) setLoadState('failed')
    })
    return () => { controller.abort(); dispose?.() }
  }, [dataset, attempt])

  return <>
    {loadState === 'loading' && <p className="freebill-workspace-status" role="status">正在加载账单…</p>}
    {loadState === 'failed' && <p className="freebill-workspace-status" role="alert">账单页面加载失败。 <button type="button" onClick={() => {
      setLoadState('loading')
      setAttempt(value => value + 1)
    }}>重试</button></p>}
    <div ref={host} />
    {trend && createPortal(<FreebillTrendPanel view={trend.view} actions={trend.actions} />, trend.view.target)}
  </>
}

function FreebillPage(services: ReactRouteServices) {
  const [dataset, setDataset] = useState<FreebillDataset>('demo')
  const id = useId()
  const tabs = useRef<Array<HTMLButtonElement | null>>([])

  function navigateTabs(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    const last = datasets.length - 1
    let next: number
    switch (event.key) {
      case 'ArrowLeft': next = index === 0 ? last : index - 1; break
      case 'ArrowRight': next = index === last ? 0 : index + 1; break
      case 'Home': next = 0; break
      case 'End': next = last; break
      default: return
    }
    const target = datasets[next]
    if (!target) return
    event.preventDefault()
    setDataset(target.key)
    tabs.current[next]?.focus()
  }

  return <div className="freebill-datasets">
    <div className="freebill-dataset-tabs" role="tablist" aria-label="账单数据集">
      {datasets.map(({ key, label }, index) => <button key={key} type="button" role="tab" id={`${id}-${key}`}
        ref={node => { tabs.current[index] = node }} aria-controls={`${id}-${key}-panel`} aria-selected={dataset === key}
        tabIndex={dataset === key ? 0 : -1} onClick={() => setDataset(key)} onKeyDown={event => navigateTabs(event, index)}>{label}</button>)}
    </div>
    {datasets.map(({ key, description }) => <div key={key} id={`${id}-${key}-panel`} role="tabpanel" aria-labelledby={`${id}-${key}`} hidden={dataset !== key}>
      {dataset === key && <>
        <p className="freebill-dataset-description">{description}</p>
        <DatasetWorkspace dataset={key} services={services} />
      </>}
    </div>)}
  </div>
}

export default function FreebillRoute(services: ReactRouteServices) {
  const { account } = services
  const generation = useSyncExternalStore(account.subscribe, account.getGeneration)
  return <FreebillPage key={generation} {...services} />
}

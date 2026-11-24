import React, { useEffect, useState, useSyncExternalStore } from 'react'
import { fetchZaohuaFurnace, fetchZaohuaFurnaceMeta, fetchZaohuaFurnaces, type ZaohuaFurnace, type ZaohuaFurnaceMeta, type ZaohuaFurnacePage, type ZaohuaFurnaceQuery } from '@/api/zaohua'
import { errorMessage } from '@/api/httpErrors'
import { SingleToolDock } from '@/components/docking/SingleToolDock'
import { useDockState } from '@/components/docking/reactDockState'
import type { ReactRouteServices } from '@/router/reactRoute'
import { compatibilityHref } from '@/router/resolveCompatibility'
import { FurnaceDetail, FurnaceTable } from './FurnaceViews'
import '../catalog-inspector.css'
import styles from './furnaces.module.css'

type Criteria = Required<ZaohuaFurnaceQuery>
type Result<Value> = { data: Value } | { error: string }
type ListResult = { criteria: Criteria; attempt: number; result: Result<ZaohuaFurnacePage> }
type DetailResult = { id: number; attempt: number; result: Result<ZaohuaFurnace> }
const initialCriteria: Criteria = { q: '', grade: '', element: '', page: 1, page_size: 40, sort_by: 'number', sort_order: 'asc' }

export default function ZaohuaFurnaces(services: ReactRouteServices) {
  const { account } = services
  useSyncExternalStore(account.subscribe, account.getSnapshot)
  return <FurnaceCatalog key={account.getGeneration()} {...services} />
}

function FurnaceCatalog({ route, navigation }: ReactRouteServices) {
  const [search, setSearch] = useState('')
  const [criteria, setCriteria] = useState(initialCriteria)
  const [attempt, setAttempt] = useState(0)
  const [meta, setMeta] = useState<Result<ZaohuaFurnaceMeta> | null>(null)
  const [list, setList] = useState<ListResult | null>(null)
  const [detail, setDetail] = useState<DetailResult | null>(null)
  const dock = useDockState('zaohua:furnaces:workspace', {
    id: 'details', title: '丹炉详情', icon: 'info', open: true,
    position: window.matchMedia('(orientation: portrait)').matches ? 'bottom' : 'right',
  }, { right: 420, bottom: 360 })

  const rawId = Array.isArray(route.query.item_id) ? route.query.item_id[0] : route.query.item_id
  const parsed = Number(rawId)
  const itemId = Number.isSafeInteger(parsed) && parsed > 0 ? parsed : 0
  const current = list?.criteria === criteria && list.attempt === attempt ? list.result : null
  const page = current && 'data' in current ? current.data : null
  const listed = itemId ? page?.items.find(item => item.item_id === itemId) : page?.items[0]
  const needDetail = itemId > 0 && !listed
  const loadedDetail = detail?.id === itemId && detail.attempt === attempt ? detail.result : null
  const selected = listed ?? (loadedDetail && 'data' in loadedDetail ? loadedDetail.data : null)

  useEffect(() => {
    const timer = window.setTimeout(() => {
      const q = search.trim()
      setCriteria(previous => q === previous.q ? previous : { ...previous, q, page: 1 })
    }, 250)
    return () => window.clearTimeout(timer)
  }, [search])

  useEffect(() => {
    const request = new AbortController()
    void fetchZaohuaFurnaceMeta(request.signal).then(data => {
      if (!request.signal.aborted) setMeta({ data })
    }, error => {
      if (!request.signal.aborted) setMeta({ error: errorMessage(error) })
    })
    return () => request.abort()
  }, [attempt])

  useEffect(() => {
    const request = new AbortController()
    void fetchZaohuaFurnaces(criteria, request.signal).then(data => {
      if (!request.signal.aborted) setList({ criteria, attempt, result: { data } })
    }, error => {
      if (!request.signal.aborted) setList({ criteria, attempt, result: { error: errorMessage(error) } })
    })
    return () => request.abort()
  }, [criteria, attempt])

  useEffect(() => {
    if (!needDetail) return
    const request = new AbortController()
    void fetchZaohuaFurnace(itemId, request.signal).then(data => {
      if (!request.signal.aborted) setDetail({ id: itemId, attempt, result: { data } })
    }, error => {
      if (!request.signal.aborted) setDetail({ id: itemId, attempt, result: { error: errorMessage(error) } })
    })
    return () => request.abort()
  }, [itemId, needDetail, attempt])

  function select(item: ZaohuaFurnace) {
    dock.open()
    if (item.item_id === itemId) return
    navigation.replace(compatibilityHref({ path: route.path, query: { ...route.query, item_id: String(item.item_id) }, hash: route.hash }))
  }

  const retry = () => setAttempt(previous => previous + 1)
  const options = meta && 'data' in meta ? meta.data : null
  return <section className={`${styles.page} zaohua-catalog-page`} aria-labelledby="furnace-title">
    <header className={styles.header}>
      <h1 id="furnace-title">造化仙缘 · 丹炉</h1>
      <p>丹炉的品阶、属性与炼丹加成。</p>
    </header>
    <SingleToolDock dock={dock} panel={selected ? <FurnaceDetail item={selected} />
      : loadedDetail && 'error' in loadedDetail ? <RequestError error={loadedDetail.error} retry={retry} />
        : <p className={styles.empty} role="status">{needDetail ? '正在读取丹炉详情…' : '选择一种丹炉查看详情'}</p>}>
      <div className={styles.toolbar}>
        <input value={search} type="search" aria-label="搜索丹炉" placeholder="搜索丹炉、描述或效果" onChange={event => setSearch(event.target.value)} />
        <select aria-label="品阶" value={criteria.grade} onChange={event => setCriteria({ ...criteria, grade: event.target.value, page: 1 })}>
          <option value="">全部品阶</option>
          {options?.grades.map(item => <option key={item.name} value={item.name}>{item.name} · {item.count}</option>)}
        </select>
        <select aria-label="五行" value={criteria.element} onChange={event => setCriteria({ ...criteria, element: event.target.value, page: 1 })}>
          <option value="">全部五行</option>
          {options?.elements.map(item => <option key={item.key} value={item.key}>{item.key === 'none' ? '无属性' : `${item.name}系`} · {item.count}</option>)}
        </select>
      </div>
      {meta && 'error' in meta && <RequestError error={meta.error} retry={retry} />}
      {current && 'error' in current && <RequestError error={current.error} retry={retry} />}
      <FurnaceTable data={page} loading={!current} selectedId={selected?.item_id} criteria={criteria} select={select} change={setCriteria} />
    </SingleToolDock>
  </section>
}

function RequestError({ error, retry }: { error: string; retry: () => void }) {
  return <div className={styles.error}><span role="alert">{error}</span><button type="button" onClick={retry}>重试</button></div>
}

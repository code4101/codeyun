import React, { useEffect, useState, useSyncExternalStore } from 'react'
import type { ZaohuaHerb } from '@/api/zaohua'
import { SingleToolDock } from '@/components/docking/SingleToolDock'
import { useDockState } from '@/components/docking/reactDockState'
import type { ReactRouteServices } from '@/router/reactRoute'
import { compatibilityHref } from '@/router/resolveCompatibility'
import { HerbMatrix } from './HerbMatrix'
import { MATRIX_GROUPS, type MatrixGroup } from './herbMatrixModel'
import { elementColor, elementLabel } from './herbPresentation'
import { HerbDetail, HerbList } from './HerbViews'
import { useHerbQueries, type HerbCriteria, type HerbView } from './useHerbQueries'
import '../catalog-inspector.css'
import './herbs.css'

const matrixGroupKey = 'zaohua:herbs:matrix-group'
const defaultCriteria: HerbCriteria = { q: '', grade: '', element: '', page: 1, page_size: 40, sort_by: 'number', sort_order: 'asc' }

function initialGroup(): MatrixGroup {
  try {
    const saved = localStorage.getItem(matrixGroupKey)
    return MATRIX_GROUPS.find(group => group.value === saved)?.value ?? 'cycle'
  } catch { return 'cycle' }
}

export default function ZaohuaHerbs(services: ReactRouteServices) {
  const { account } = services
  useSyncExternalStore(account.subscribe, account.getSnapshot)
  return <HerbCatalog key={account.getGeneration()} {...services} />
}

function HerbCatalog({ route, navigation }: ReactRouteServices) {
  const [view, setView] = useState<HerbView>('matrix')
  const [group, setGroup] = useState(initialGroup)
  const [search, setSearch] = useState('')
  const [criteria, setCriteria] = useState(defaultCriteria)
  const [revision, setRevision] = useState(0)
  const dock = useDockState('zaohua:herbs:workspace', {
    id: 'details', title: '药材详情', icon: 'info', open: true,
    position: window.matchMedia('(orientation: portrait)').matches ? 'bottom' : 'right',
  }, { right: 420, bottom: 360 })

  const raw = Number(Array.isArray(route.query.item_id) ? route.query.item_id[0] : route.query.item_id)
  const itemId = Number.isSafeInteger(raw) && raw > 0 ? raw : 0
  const { meta, matrix, list, selected, detailError, awaitingDetail } = useHerbQueries(view, criteria, itemId, revision)
  const options = meta && 'data' in meta ? meta.data : null
  const visibleResult = view === 'matrix' ? matrix : list
  const gradeColor = options?.grades.find(item => item.name === criteria.grade)?.color_hex

  useEffect(() => {
    if (view !== 'list') return
    const timer = window.setTimeout(() => {
      const q = search.trim()
      setCriteria(previous => previous.q === q ? previous : { ...previous, q, page: 1 })
    }, 250)
    return () => window.clearTimeout(timer)
  }, [search, view])

  function changeGroup(next: MatrixGroup) {
    setGroup(next)
    try { localStorage.setItem(matrixGroupKey, next) } catch { /* The matrix works without storage. */ }
  }

  function select(item: ZaohuaHerb) {
    dock.open()
    if (item.item_id !== itemId) navigation.replace(compatibilityHref({
      path: route.path, query: { ...route.query, item_id: String(item.item_id) }, hash: route.hash,
    }))
  }

  const retry = () => setRevision(previous => previous + 1)
  return <section className="herb-page zaohua-catalog-page" aria-labelledby="herb-page-title">
    <header className="page-head"><h1 id="herb-page-title">造化仙缘 · 药材</h1><p>灵草的品阶、五行、灵气与炼丹用途。</p></header>
    <SingleToolDock dock={dock} panel={selected ? <HerbDetail item={selected} navigation={navigation} />
      : detailError ? <LoadError error={detailError} retry={retry} />
        : <p className="detail-empty" role="status">{awaitingDetail ? '正在读取药材详情…' : '选择一种药材查看详情'}</p>}>
      <div className="toolbar">
        <select className="view-mode-select" aria-label="药材视图" value={view} onChange={event => setView(event.target.value as HerbView)}>
          <option value="matrix">归纳表</option><option value="list">明细</option>
        </select>
        {view === 'matrix' ? <>
          <select className="matrix-group-select" aria-label="规律类别" value={group} onChange={event => changeGroup(event.target.value as MatrixGroup)}>
            {MATRIX_GROUPS.map(item => <option key={item.value} value={item.value}>{item.code ? `${item.code} · ${item.label}` : item.label}</option>)}
          </select>
          {group !== 'shop' && <span className="efficiency-legend" title="种效 = 炼丹属性绝对值总和 ÷ 种植日数 × 30；格效 = 炼丹属性绝对值总和 ÷ 占格数。">
            <b>单元格第3行：种效 / 格效</b><small>每30日属性 / 每格属性</small></span>}
        </> : <>
          <input className="search-input" type="search" value={search} aria-label="搜索药材" placeholder="搜索药材、描述或丹药" onChange={event => setSearch(event.target.value)} />
          <select className="grade-select" aria-label="品阶筛选" value={criteria.grade} style={{ color: gradeColor }}
            onChange={event => setCriteria({ ...criteria, grade: event.target.value, page: 1 })}>
            <option value="">全部品阶</option>
            {options?.grades.map(item => <option key={item.name} value={item.name}>{item.order} · {item.name} · {item.count}</option>)}
          </select>
          <select className="element-select" aria-label="五行筛选" value={criteria.element} style={{ color: criteria.element ? elementColor(criteria.element) : undefined }}
            onChange={event => setCriteria({ ...criteria, element: event.target.value, page: 1 })}>
            <option value="">全部所属五行</option>
            {options?.elements.map(item => <option key={item.key} value={item.key}>{elementLabel(item.key, item.name)} · {item.count}</option>)}
          </select>
        </>}
      </div>
      {view === 'list' && meta && 'error' in meta && <LoadError error={meta.error} retry={retry} />}
      {visibleResult && 'error' in visibleResult && <LoadError error={visibleResult.error} retry={retry} />}
      <div className="list-pane" aria-busy={!visibleResult}>
        {view === 'matrix' ? <HerbMatrix herbs={matrix && 'data' in matrix ? matrix.data : []} group={group}
          selected={selected?.item_id} onSelect={select} loading={!matrix} />
          : <HerbList data={list && 'data' in list ? list.data : null} criteria={criteria} change={setCriteria}
            selected={selected?.item_id} onSelect={select} loading={!list} />}
      </div>
    </SingleToolDock>
  </section>
}

function LoadError({ error, retry }: { error: string; retry: () => void }) {
  return <div className="herb-load-error"><span role="alert">{error}</span><button type="button" onClick={retry}>重试</button></div>
}

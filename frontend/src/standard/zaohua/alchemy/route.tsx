import React, { useEffect, useState, useSyncExternalStore } from 'react'
import type { ZaohuaAlchemyRecipe } from '@/api/zaohua'
import { SingleToolDock } from '@/components/docking/SingleToolDock'
import { useDockState } from '@/components/docking/reactDockState'
import type { ReactRouteServices } from '@/router/reactRoute'
import { compatibilityHref } from '@/router/resolveCompatibility'
import { RecipeDetail, RecipeList, RecipeMatrix } from './RecipeViews'
import { loadPreference, savePreference } from './solverStorage'
import { useRecipeQueries, type RecipeCriteria, type RecipeView } from './useRecipeQueries'
import '../catalog-inspector.css'
import './alchemy.css'

const gradeKey = 'zaohua:alchemy:grade-filter'
const viewKey = 'zaohua:alchemy:view-mode'

export default function ZaohuaAlchemy(services: ReactRouteServices) {
  const { account } = services
  useSyncExternalStore(account.subscribe, account.getSnapshot)
  return <AlchemyCatalog key={account.getGeneration()} {...services} />
}

function AlchemyCatalog({ route, navigation }: ReactRouteServices) {
  const [view, setView] = useState<RecipeView>(() => loadPreference(viewKey) === 'list' ? 'list' : 'matrix')
  const [search, setSearch] = useState('')
  const [criteria, setCriteria] = useState<RecipeCriteria>(() => ({
    q: '', grade: loadPreference(gradeKey), sort_by: 'grade', sort_order: 'asc', page: 1, page_size: 40,
  }))
  const [revision, setRevision] = useState(0)
  const dock = useDockState('zaohua:alchemy:workspace', {
    id: 'details', title: '丹药详情', icon: 'info', open: true,
    position: window.matchMedia('(orientation: portrait)').matches ? 'bottom' : 'right',
  }, { right: 420, bottom: 360 })

  const rawId = Number(Array.isArray(route.query.recipe_id) ? route.query.recipe_id[0] : route.query.recipe_id)
  const id = Number.isSafeInteger(rawId) && rawId > 0 ? rawId : 0
  const { meta, matrix, list, selected, furnaces, awaitingDetail, detailError } = useRecipeQueries(view, criteria, id, revision)
  const options = meta && 'data' in meta ? meta.data : null
  const visibleResult = view === 'matrix' ? matrix : list
  const detail = selected ? <RecipeDetail recipe={selected} furnaces={furnaces && 'data' in furnaces ? furnaces.data : null}
    furnaceError={furnaces && 'error' in furnaces ? furnaces.error : ''} retry={retry} />
    : detailError ? <LoadError error={detailError} retry={retry} />
      : <p className="detail-empty" role="status">{awaitingDetail ? '正在读取丹方…' : '选择一种丹药查看详情'}</p>

  useEffect(() => {
    if (view !== 'list') return
    const timer = window.setTimeout(() => {
      const q = search.trim()
      setCriteria(previous => q === previous.q ? previous : { ...previous, q, page: 1 })
    }, 250)
    return () => window.clearTimeout(timer)
  }, [view, search])

  function retry() { setRevision(previous => previous + 1) }

  function select(recipe: ZaohuaAlchemyRecipe) {
    dock.open()
    if (recipe.recipe_id !== id) navigation.replace(compatibilityHref({
      path: route.path, query: { ...route.query, recipe_id: String(recipe.recipe_id) }, hash: route.hash,
    }))
  }

  return <section className="alchemy-page zaohua-catalog-page" aria-labelledby="alchemy-title">
    <header className="page-head"><h1 id="alchemy-title">造化仙缘 · 丹药</h1><p>丹药、五行需求与炉内规则的静态逆向数据。</p></header>
    <SingleToolDock dock={dock} panel={detail}>
      <div className="toolbar">
        <select className="view-mode-select" aria-label="丹药视图" value={view} onChange={event => {
          const value = event.target.value as RecipeView
          setView(value)
          savePreference(viewKey, value)
        }}><option value="matrix">归纳表</option><option value="list">明细</option></select>
        {view === 'list' && <>
          <input className="search-input" type="search" aria-label="搜索丹药" placeholder="搜索丹药、药材或规则" value={search}
            onChange={event => setSearch(event.target.value)} />
          <select className="grade-select" aria-label="品阶筛选" value={criteria.grade}
            style={{ color: options?.grades.find(item => item.name === criteria.grade)?.color_hex }} onChange={event => {
              const grade = event.target.value
              setCriteria({ ...criteria, grade, page: 1 })
              savePreference(gradeKey, grade)
            }}>
            <option value="">全部品阶</option>
            {options?.grades.map(item => <option key={item.name} value={item.name}>{item.order} · {item.name} · {item.count}</option>)}
          </select>
        </>}
      </div>
      {meta && 'error' in meta && <LoadError error={meta.error} retry={retry} />}
      {visibleResult && 'error' in visibleResult && <LoadError error={visibleResult.error} retry={retry} />}
      <div className="list-pane" aria-busy={!visibleResult}>
        {view === 'matrix' ? <RecipeMatrix meta={options} recipes={matrix && 'data' in matrix ? matrix.data : []} loading={!meta || !matrix} />
          : <RecipeList data={list && 'data' in list ? list.data : null} criteria={criteria} change={setCriteria}
            selected={selected?.recipe_id} onSelect={select} loading={!list} />}
      </div>
    </SingleToolDock>
  </section>
}

function LoadError({ error, retry }: { error: string; retry: () => void }) {
  return <div className="catalog-load-error"><span role="alert">{error}</span><button type="button" onClick={retry}>重试</button></div>
}

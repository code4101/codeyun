import React, { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import { errorMessage } from '@/api/httpErrors'
import {
  fetchZaohuaHerbMeta, fetchZaohuaHerbs, fetchZaohuaPastureMeta, solveZaohuaPasture,
  type ZaohuaHerb, type ZaohuaHerbMeta, type ZaohuaPastureBuilding, type ZaohuaPastureMeta,
} from '@/api/zaohua'
import type { ReactRouteServices } from '@/router/reactRoute'
import { currentCatalogResponse, readCatalog, readCatalogPages, type CatalogResponse } from '../components/catalogRequests'
import { PastureBoard, StrategyEditor } from './PastureBoard'
import { PlanDialog, SavedPlans } from './PlanControls'
import {
  boundedInteger, loadPlans, loadSettings, pastureConfigKey, realms, relevantBuildings, writePlans, writeSettings,
  type PastureConfig, type SavedPlan,
} from './pastureState'
import { usePlantingPlan } from './usePlantingPlan'
import { createUuid } from '@/utils/randomId'
import '../catalog-inspector.css'
import './pasture.css'

const emptyHerbs: ZaohuaHerb[] = []
const emptyBuildings: ZaohuaPastureBuilding[] = []
type HerbCatalog = { meta: ZaohuaHerbMeta; herbs: ZaohuaHerb[] }
type PlanPrompt = { kind: 'save'; name: string } | { kind: 'delete'; name: string; id: string }

async function loadHerbs(signal: AbortSignal): Promise<HerbCatalog> {
  const [meta, herbs] = await Promise.all([
    fetchZaohuaHerbMeta(signal),
    readCatalogPages(page => fetchZaohuaHerbs({ page, page_size: 200, sort_by: 'grade' }, signal), signal),
  ])
  return { meta, herbs }
}

export default function ZaohuaPasture({ account }: ReactRouteServices) {
  useSyncExternalStore(account.subscribe, account.getSnapshot)
  return <PastureWorkspace key={account.getGeneration()} />
}

function PastureWorkspace() {
  const [settings, setSettings] = useState(loadSettings)
  const [plans, setPlans] = useState(loadPlans)
  const [selectedPlan, setSelectedPlan] = useState('')
  const [prompt, setPrompt] = useState<PlanPrompt | null>(null)
  const [revision, setRevision] = useState(0)
  const [metadata, setMetadata] = useState<CatalogResponse<ZaohuaPastureMeta> | null>(null)
  const [catalog, setCatalog] = useState<CatalogResponse<HerbCatalog> | null>(null)
  const [solving, setSolving] = useState(false)
  const [actionError, setActionError] = useState('')
  const request = useRef<AbortController | null>(null)
  const key = pastureConfigKey(settings)
  const solution = settings.solutionKey === key ? settings.solution : null
  const herbMode = settings.productionType === 'herb'
  const showStrategy = Boolean(solution && herbMode)
  const meta = currentCatalogResponse(metadata, revision)
  const herbResult = currentCatalogResponse(catalog, revision)
  const herbCatalog = herbResult && 'data' in herbResult ? herbResult.data : null
  const buildings = meta && 'data' in meta ? meta.data.buildings : emptyBuildings
  const herbs = herbCatalog?.herbs ?? emptyHerbs
  const planting = usePlantingPlan(showStrategy ? solution : null, settings.strategyRows, herbs)

  useEffect(() => { writeSettings(settings) }, [settings])
  useLayoutEffect(() => () => request.current?.abort(), [])
  useEffect(() => readCatalog(fetchZaohuaPastureMeta, result => setMetadata({ revision, result })), [revision])
  useEffect(() => {
    if (!showStrategy || catalog?.revision === revision) return
    return readCatalog(loadHerbs, result => setCatalog({ revision, result }))
  }, [catalog?.revision, revision, showStrategy])

  function cancelSolve() {
    request.current?.abort()
    request.current = null
    setSolving(false)
    setActionError('')
  }

  function changeConfig(change: Partial<PastureConfig>) {
    cancelSolve()
    setSelectedPlan('')
    setSettings(previous => {
      const next = { ...previous, ...change }
      next.specialCellCount = Math.min(next.specialCellCount, next.plotCount)
      if (pastureConfigKey(next) !== previous.solutionKey) {
        next.solution = null
        next.solutionKey = ''
      }
      return next
    })
  }

  async function solve() {
    cancelSolve()
    const controller = new AbortController()
    request.current = controller
    setSelectedPlan('')
    setSolving(true)
    try {
      const result = await solveZaohuaPasture({
        plot_count: settings.plotCount, special_cell_count: settings.specialCellCount,
        production_mode: 'target_ratio', herb_count: herbMode ? 1 : 0, pool_count: herbMode ? 0 : 1,
        enabled_building_ids: relevantBuildings(settings.productionType).filter(id => settings.enabledBonusIds.includes(id)),
        building_counts: {}, exact_building_counts: false,
      }, controller.signal)
      if (controller.signal.aborted) return
      setSettings(previous => pastureConfigKey(previous) === key ? { ...previous, solution: result, solutionKey: key } : previous)
    } catch (error) {
      if (!controller.signal.aborted) setActionError(errorMessage(error))
    } finally {
      if (request.current === controller && !controller.signal.aborted) {
        request.current = null
        setSolving(false)
      }
    }
  }

  function loadPlan(plan: SavedPlan) {
    cancelSolve()
    const { id, name: _name, updatedAt: _updatedAt, ...data } = structuredClone(plan)
    setSettings({ ...data, solutionKey: pastureConfigKey(data) })
    setSelectedPlan(id)
  }

  function confirmPlan(name: string) {
    if (!prompt) return
    let next: SavedPlan[]
    let active = selectedPlan
    if (prompt.kind === 'delete') {
      const id = prompt.id
      next = plans.filter(plan => plan.id !== id)
      if (active === id) active = ''
    } else {
      if (!solution) return
      const { solutionKey: _solutionKey, ...data } = settings
      const id = createUuid()
      next = [{ ...data, id, name, solution, updatedAt: Date.now() }, ...plans]
      active = id
    }
    if (writePlans(next)) {
      setPlans(next)
      setSelectedPlan(active)
      setActionError('')
    } else setActionError('无法写入浏览器存储，方案未修改。')
    setPrompt(null)
  }

  const bonusBuildings = buildings.filter(building => relevantBuildings(settings.productionType).includes(building.build_id))
  const loadError = [meta, showStrategy ? herbResult : null].flatMap(result => result && 'error' in result ? [result.error] : [])
  const layoutLabel = herbMode ? '灵田布局' : '灵池布局'

  return <section className="pasture-page zaohua-catalog-page" aria-labelledby="pasture-title">
    <header className="page-header">
      <h1 id="pasture-title">洞天求解</h1>
      <div className="config-row">
        <select className="realm-select" aria-label="境界" value={settings.realm} onChange={event => {
          const realm = realms.find(item => item.label === event.target.value)
          if (realm) changeConfig({ realm: realm.label, plotCount: realm.count })
        }}>
          {realms.map(realm => <option key={realm.label} value={realm.label}>{realm.label} · {realm.count}格</option>)}
        </select>
        <label className="special-label">特殊格子
          <input className="special-count" type="number" aria-label="特殊格子数量" min={0} max={settings.plotCount}
            value={settings.specialCellCount} onChange={event => changeConfig({ specialCellCount: boundedInteger(event.target.value, 0, settings.plotCount, 0) })} />
        </label>
      </div>
      <div className="config-row">
        <select className="production-select" aria-label="生产类型" value={settings.productionType}
          onChange={event => changeConfig({ productionType: event.target.value === 'pool' ? 'pool' : 'herb' })}>
          <option value="herb">灵田布局</option>
          <option value="pool">灵池布局</option>
        </select>
        {bonusBuildings.map(building => <label className="bonus-toggle" key={building.build_id}>
          {building.name}<input type="checkbox" aria-label={`${building.name}允许使用`} checked={settings.enabledBonusIds.includes(building.build_id)}
            onChange={event => changeConfig({ enabledBonusIds: event.target.checked
              ? [...settings.enabledBonusIds, building.build_id] : settings.enabledBonusIds.filter(id => id !== building.build_id) })} />
        </label>)}
      </div>
      <div className="action-row">
        <button className="primary" type="button" disabled={solving} onClick={() => void solve()}>{solving ? '正在求解…' : '求解'}</button>
        <button type="button" disabled={!solution || solving} onClick={() => setPrompt({ kind: 'save', name: `${settings.realm} · ${layoutLabel}` })}>保存方案</button>
      </div>
      {loadError.length > 0 && <div className="action-row" role="alert">
        <span>{loadError.join('；')}</span><button type="button" onClick={() => setRevision(value => value + 1)}>重试读取资料</button>
      </div>}
      {actionError && <div role="alert">{actionError}</div>}
    </header>
    <div className={`workspace${plans.length ? ' has-saved-plans' : ''}`}>
      <section className="board-panel" aria-label="最优布局" aria-busy={solving}>
        <div className="section-title">最优布局 {solution && <small>{Math.round(solution.total_value)}倍</small>}</div>
        {solution && <PastureBoard solution={solution} buildings={buildings} herbs={herbs} plan={planting.plan} />}
        {showStrategy && <StrategyEditor meta={herbCatalog?.meta ?? null} herbs={herbs} rows={settings.strategyRows} {...planting}
          change={strategyRows => setSettings(previous => ({ ...previous, strategyRows }))} />}
      </section>
      {plans.length > 0 && <SavedPlans plans={plans} selected={selectedPlan} load={loadPlan}
        remove={plan => setPrompt({ kind: 'delete', id: plan.id, name: plan.name })} />}
    </div>
    {prompt && <PlanDialog prompt={prompt} cancel={() => setPrompt(null)} confirm={confirmPlan} />}
  </section>
}

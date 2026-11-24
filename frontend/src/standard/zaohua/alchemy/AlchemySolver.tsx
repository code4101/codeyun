import React, { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { solveZaohuaAlchemy, type ZaohuaAlchemyRecipe, type ZaohuaAlchemySolveResult, type ZaohuaFurnace } from '@/api/zaohua'
import { errorMessage } from '@/api/httpErrors'
import { AlchemyFormulaDiagram } from '../components/AlchemyFormulaDiagram'
import { furnaceSelectionKey, loadPreference, mergeHerbs, readHerbPool, readSolverResult, savePreference, solveInitialLimit, solveMaximumLimit, solverResultKey, storeHerbPool, storeSolverResult, type HerbPool } from './solverStorage'

function size(furnace: ZaohuaFurnace) {
  const { yang_grid_size: yang, yin_grid_size: yin } = furnace
  return `阳 ${yang.width}×${yang.height} · 阴 ${yin.width}×${yin.height}`
}

export function AlchemySolver({ recipe, furnaces, furnaceError, retry }: {
  recipe: ZaohuaAlchemyRecipe; furnaces: ZaohuaFurnace[] | null; furnaceError: string; retry: () => void
}) {
  const [search, setSearch] = useState('')
  const [preferredFurnace, setPreferredFurnace] = useState(() => Number(loadPreference(furnaceSelectionKey)))
  const [pool, setPool] = useState(() => readHerbPool(recipe.recipe_id))
  const furnace = furnaces?.find(item => item.item_id === preferredFurnace) ?? furnaces?.[0]
  const query = search.trim().toLowerCase()
  const options = furnaces?.filter(item => item.item_id === furnace?.item_id || item.name.toLowerCase().includes(query))
  const mergeResult = useCallback((result: ZaohuaAlchemySolveResult) => setPool(previous => mergeHerbs(previous, result)), [])

  useEffect(() => {
    if (pool.herbs.length || pool.disabled_ids.length) storeHerbPool(recipe.recipe_id, pool)
  }, [pool, recipe.recipe_id])
  useEffect(() => {
    if (furnace) savePreference(furnaceSelectionKey, String(furnace.item_id))
  }, [furnace])

  return <>
    <dt>丹炉</dt><dd>
      {furnaceError ? <div className="solver-error"><span role="alert">{furnaceError}</span> <button type="button" onClick={retry}>重试</button></div>
        : !furnaces ? <span role="status">正在读取丹炉…</span>
          : !furnaces.length ? <span>暂无丹炉</span> : <div className="furnace-controls">
            <input type="search" aria-label="搜索丹炉" placeholder="搜索丹炉" value={search} onChange={event => setSearch(event.target.value)} />
            <select aria-label="选择丹炉" value={furnace?.item_id ?? ''} onChange={event => setPreferredFurnace(Number(event.target.value))}>
              {options?.map(item => <option key={item.item_id} value={item.item_id}>{item.name} · {size(item)}</option>)}
            </select>
            {furnace?.icon_url && <img src={furnace.icon_url} alt="" />}
          </div>}
    </dd>
    <dt>求解</dt><dd>{furnace ? <SolverSession key={furnace.item_id} recipe={recipe} furnace={furnace}
      pool={pool} setPool={setPool} mergeResult={mergeResult} /> : <button type="button" disabled>求解</button>}</dd>
  </>
}

function SolverSession({ recipe, furnace, pool, setPool, mergeResult }: {
  recipe: ZaohuaAlchemyRecipe; furnace: ZaohuaFurnace; pool: HerbPool; setPool: (next: HerbPool) => void
  mergeResult: (result: ZaohuaAlchemySolveResult) => void
}) {
  const [limit, setLimit] = useState(solveInitialLimit)
  const [result, setResult] = useState(() => readSolverResult(recipe, furnace.item_id, pool.disabled_ids, solveInitialLimit))
  const [solving, setSolving] = useState(false)
  const [error, setError] = useState('')
  const inFlight = useRef<AbortController | null>(null)

  useLayoutEffect(() => () => inFlight.current?.abort(), [])
  useEffect(() => { if (result) mergeResult(result) }, [result, mergeResult])

  async function run(next: number, excluded: number[]) {
    inFlight.current?.abort()
    inFlight.current = null
    setError('')
    setLimit(next)
    const cached = readSolverResult(recipe, furnace.item_id, excluded, next)
    if (cached) {
      setSolving(false)
      setResult(cached)
      return
    }

    const controller = new AbortController()
    const key = solverResultKey(recipe, furnace.item_id, excluded, next)
    inFlight.current = controller
    setSolving(true)
    try {
      const response = await solveZaohuaAlchemy(recipe.recipe_id, {
        furnace_item_id: furnace.item_id, limit: next, excluded_item_ids: excluded,
      }, controller.signal)
      if (controller.signal.aborted) return
      if (response.recipe_id !== recipe.recipe_id || response.furnace.item_id !== furnace.item_id) {
        throw new Error('求解返回的丹方或丹炉与请求不符')
      }
      setResult(response)
      storeSolverResult(key, response)
    } catch (caught) {
      if (!controller.signal.aborted) {
        setResult(null)
        setError(errorMessage(caught))
      }
    } finally {
      if (inFlight.current === controller && !controller.signal.aborted) {
        inFlight.current = null
        setSolving(false)
      }
    }
  }

  function toggle(itemId: number) {
    const excluded = pool.disabled_ids.includes(itemId) ? pool.disabled_ids.filter(id => id !== itemId) : [...pool.disabled_ids, itemId]
    setPool({ ...pool, disabled_ids: excluded })
    void run(solveInitialLimit, excluded)
  }

  return <div className="solver-module" aria-busy={solving}>
    <div className="solver-actions">
      <button type="button" disabled={solving} onClick={() => void run(solveInitialLimit, pool.disabled_ids)}>{solving ? '求解中…' : '求解'}</button>
      {result && <span className="solver-scope">{result.exhaustive ? '已穷尽当前模型' : '当前搜索范围'} · {result.search_nodes.toLocaleString()} 节点</span>}
    </div>
    {!!pool.herbs.length && <ul className="solver-herb-pool" aria-label="可用药材池">{pool.herbs.map(herb => {
      const excluded = pool.disabled_ids.includes(herb.item_id)
      return <li key={herb.item_id}><button type="button" className={excluded ? 'is-disabled' : undefined} aria-pressed={excluded}
        aria-label={`${excluded ? '恢复' : '停用'}${herb.name}`} title={herb.name} onClick={() => toggle(herb.item_id)}>
        {herb.icon_url ? <img src={herb.icon_url} alt="" onError={event => { event.currentTarget.style.visibility = 'hidden' }} /> : <span>{herb.name.slice(0, 1)}</span>}
      </button></li>
    })}</ul>}
    {error ? <p className="solver-error" role="alert">{error}</p> : result && <SolverOutput result={result} />}
    {result?.has_more && limit < solveMaximumLimit && <button type="button" className="load-more-solutions" disabled={solving}
      onClick={() => void run(Math.min(solveMaximumLimit, limit + 5), pool.disabled_ids)}>{solving ? '加载中…' : '加载更多 5 个'}</button>}
    <p className="solver-note">按最高品级逐级降级。阴炉反转与 C 类异灵根采用有界补偿。</p>
  </div>
}

function SolverOutput({ result }: { result: ZaohuaAlchemySolveResult }) {
  if (!result.solutions.length) return <p className="solver-empty">{result.exhaustive ? '当前炉形与品级降级范围内没有可行解。' : '当前搜索上限内尚未找到可行解。'}</p>
  return <ol className="solution-list" aria-label="求解结果">{result.solutions.map(solution => <li className="solution-item" key={solution.rank}>
    <div className="solution-summary">
      <strong className="solution-rank">{solution.rank}</strong>
      <dl><div className="is-primary-metric"><dt>品级</dt><dd>{solution.grade_groups.map(group => `${group.grade_rank}×${group.count}`).join(' ')}</dd></div>
        <div><dt>成丹</dt><dd>{solution.base_yield}{!!solution.rule_bonus && <em>+{solution.rule_bonus}</em>}</dd></div></dl>
      {!solution.rule_supported && <i className="rule-pending">规则待补</i>}
    </div>
    <div className="solution-diagram"><AlchemyFormulaDiagram solution={solution}
      yang={result.furnace.yang_grid_size} yin={result.furnace.yin_grid_size} /></div>
  </li>)}</ol>
}

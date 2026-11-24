import type { ZaohuaAlchemyRecipe, ZaohuaAlchemySolveResult } from '@/api/zaohua'

export const solveInitialLimit = 5
export const solveMaximumLimit = 100
export const furnaceSelectionKey = 'zaohua:alchemy:furnace-item-id'
const schemaVersion = 5
type SolverHerb = ZaohuaAlchemySolveResult['available_herbs'][number]

export interface HerbPool {
  herbs: SolverHerb[]
  disabled_ids: number[]
}

export function loadPreference(key: string) {
  try { return localStorage.getItem(key) ?? '' } catch { return '' }
}

export function savePreference(key: string, value: string) {
  try {
    if (value) localStorage.setItem(key, value)
    else localStorage.removeItem(key)
  } catch { /* Preferences are optional. */ }
}

function herbPoolKey(recipeId: number) { return `zaohua:alchemy:solver-herbs:${recipeId}` }

export function readHerbPool(recipeId: number): HerbPool {
  try {
    const saved = JSON.parse(loadPreference(herbPoolKey(recipeId)) || '{}') as Partial<HerbPool>
    return {
      herbs: Array.isArray(saved.herbs) ? saved.herbs : [],
      disabled_ids: Array.isArray(saved.disabled_ids) ? saved.disabled_ids.filter(Number.isInteger) : [],
    }
  } catch { return { herbs: [], disabled_ids: [] } }
}

export function storeHerbPool(recipeId: number, state: HerbPool) {
  savePreference(herbPoolKey(recipeId), JSON.stringify(state))
}

export function solverResultKey(recipe: Pick<ZaohuaAlchemyRecipe, 'source_build_id' | 'recipe_id'>, furnaceId: number, excluded: number[], limit: number) {
  return ['zaohua:alchemy:solver-result:', `v${schemaVersion}`, recipe.source_build_id || 'unknown', recipe.recipe_id,
    `f${furnaceId || '-'}`, `e${[...excluded].sort((a, b) => a - b).join(',') || '-'}`, `l${limit}`].join(':')
}

export function readSolverResult(recipe: ZaohuaAlchemyRecipe, furnaceId: number, excluded: number[], limit: number) {
  try {
    const cached = JSON.parse(loadPreference(solverResultKey(recipe, furnaceId, excluded, limit)) || 'null')
    const result = cached?.result as ZaohuaAlchemySolveResult | undefined
    return cached?.schema_version === schemaVersion && result?.recipe_id === recipe.recipe_id
      && result.furnace?.item_id === furnaceId && Array.isArray(result.solutions) ? result : null
  } catch { return null }
}

export function storeSolverResult(key: string, result: ZaohuaAlchemySolveResult) {
  savePreference(key, JSON.stringify({ schema_version: schemaVersion, cached_at: Date.now(), result }))
}

export function mergeHerbs(state: HerbPool, result: ZaohuaAlchemySolveResult): HerbPool {
  const items = new Map(state.herbs.map(item => [item.item_id, item]))
  for (const herb of result.available_herbs ?? []) items.set(herb.item_id, herb)
  return { ...state, herbs: [...items.values()].sort((a, b) => a.price - b.price || a.item_id - b.item_id) }
}

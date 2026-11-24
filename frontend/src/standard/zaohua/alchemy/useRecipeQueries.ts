import { useEffect, useState } from 'react'
import { fetchZaohuaAlchemyMeta, fetchZaohuaAlchemyRecipe, fetchZaohuaAlchemyRecipes, fetchZaohuaFurnaces, type ZaohuaAlchemyMeta, type ZaohuaAlchemyQuery, type ZaohuaAlchemyRecipe, type ZaohuaAlchemyRecipePage, type ZaohuaFurnace } from '@/api/zaohua'
import { currentCatalogResponse, readCatalog, readCatalogPages, type CatalogResponse } from '../components/catalogRequests'

export type RecipeView = 'matrix' | 'list'
export type RecipeCriteria = Required<ZaohuaAlchemyQuery>

const loadMatrix = (signal: AbortSignal) => readCatalogPages(
  page => fetchZaohuaAlchemyRecipes({ sort_by: 'grade', sort_order: 'asc', page, page_size: 200 }, signal), signal,
)
const loadFurnaces = (signal: AbortSignal) => readCatalogPages(
  page => fetchZaohuaFurnaces({ sort_by: 'number', sort_order: 'asc', page, page_size: 100 }, signal), signal,
)

export function useRecipeQueries(view: RecipeView, criteria: RecipeCriteria, recipeId: number, revision: number) {
  const [metaResponse, setMeta] = useState<CatalogResponse<ZaohuaAlchemyMeta> | null>(null)
  const [matrixResponse, setMatrix] = useState<CatalogResponse<ZaohuaAlchemyRecipe[]> | null>(null)
  const [listResponse, setList] = useState<(CatalogResponse<ZaohuaAlchemyRecipePage> & { criteria: RecipeCriteria }) | null>(null)
  const [detailResponse, setDetail] = useState<(CatalogResponse<ZaohuaAlchemyRecipe> & { id: number }) | null>(null)
  const [furnaceResponse, setFurnaces] = useState<CatalogResponse<ZaohuaFurnace[]> | null>(null)
  const meta = currentCatalogResponse(metaResponse, revision)
  const matrix = currentCatalogResponse(matrixResponse, revision)
  const list = listResponse?.criteria === criteria ? currentCatalogResponse(listResponse, revision) : null
  const detail = detailResponse?.id === recipeId ? currentCatalogResponse(detailResponse, revision) : null
  const furnaces = currentCatalogResponse(furnaceResponse, revision)
  const matrixItems = matrix && 'data' in matrix ? matrix.data : []
  const listItems = list && 'data' in list ? list.data.items : []
  const listed = recipeId > 0 ? (view === 'matrix' ? matrixItems : listItems).find(item => item.recipe_id === recipeId)
    ?? (view === 'matrix' ? listItems : matrixItems).find(item => item.recipe_id === recipeId) : undefined
  const first = view === 'matrix' ? matrixItems.find(item => item.output.grade_name === criteria.grade) ?? matrixItems[0] : listItems[0]
  const selected = recipeId ? listed ?? (detail && 'data' in detail ? detail.data : null) : first
  const awaitingDetail = recipeId > 0 && !listed && !detail

  useEffect(() => readCatalog(fetchZaohuaAlchemyMeta, result => setMeta({ revision, result })), [revision])

  useEffect(() => {
    if (view === 'matrix' && !matrix) return readCatalog(loadMatrix, result => setMatrix({ revision, result }))
  }, [view, matrix, revision])

  useEffect(() => {
    if (view === 'list' && !list) return readCatalog(signal => fetchZaohuaAlchemyRecipes(criteria, signal), result => setList({ revision, criteria, result }))
  }, [view, criteria, list, revision])

  useEffect(() => {
    if (awaitingDetail) return readCatalog(signal => fetchZaohuaAlchemyRecipe(recipeId, signal), result => setDetail({ id: recipeId, revision, result }))
  }, [recipeId, awaitingDetail, revision])

  const hasRecipe = Boolean(selected)
  useEffect(() => {
    if (hasRecipe && !furnaces) return readCatalog(loadFurnaces, result => setFurnaces({ revision, result }))
  }, [hasRecipe, furnaces, revision])

  return { meta, matrix, list, selected, furnaces, awaitingDetail, detailError: detail && 'error' in detail && !listed ? detail.error : '' }
}

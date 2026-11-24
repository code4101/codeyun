import { useEffect, useState } from 'react'
import { fetchZaohuaHerb, fetchZaohuaHerbMeta, fetchZaohuaHerbs, type ZaohuaHerb, type ZaohuaHerbMeta, type ZaohuaHerbPage, type ZaohuaHerbQuery } from '@/api/zaohua'
import { currentCatalogResponse as unwrap, readCatalog as read, readCatalogPages, type CatalogResponse as RecordOf } from '../components/catalogRequests'

export type HerbCriteria = Required<ZaohuaHerbQuery>
export type HerbView = 'matrix' | 'list'
const loadMatrix = (signal: AbortSignal) => readCatalogPages(
  page => fetchZaohuaHerbs({ sort_by: 'grade', sort_order: 'asc', page, page_size: 200 }, signal), signal,
)

export function useHerbQueries(view: HerbView, criteria: HerbCriteria, itemId: number, revision: number) {
  const [meta, setMeta] = useState<RecordOf<ZaohuaHerbMeta> | null>(null)
  const [matrix, setMatrix] = useState<RecordOf<ZaohuaHerb[]> | null>(null)
  const [list, setList] = useState<(RecordOf<ZaohuaHerbPage> & { criteria: HerbCriteria }) | null>(null)
  const [detail, setDetail] = useState<(RecordOf<ZaohuaHerb> & { id: number }) | null>(null)
  const metaResult = unwrap(meta, revision)
  const matrixResult = unwrap(matrix, revision)
  const listResult = list?.criteria === criteria ? unwrap(list, revision) : null
  const detailResult = detail?.id === itemId ? unwrap(detail, revision) : null
  const matrixItems = matrixResult && 'data' in matrixResult ? matrixResult.data : []
  const listItems = listResult && 'data' in listResult ? listResult.data.items : []
  const listed = itemId > 0 ? (view === 'matrix' ? matrixItems : listItems).find(item => item.item_id === itemId)
    ?? (view === 'matrix' ? listItems : matrixItems).find(item => item.item_id === itemId) : undefined
  const detailData = detailResult && 'data' in detailResult ? detailResult.data : null
  const awaitingDetail = itemId > 0 && !listed && !detailResult

  useEffect(() => {
    if (view === 'list' && !metaResult) return read(fetchZaohuaHerbMeta, result => setMeta({ revision, result }))
  }, [view, revision, metaResult])

  useEffect(() => {
    if (view === 'matrix' && !matrixResult) return read(loadMatrix, result => setMatrix({ revision, result }))
  }, [view, revision, matrixResult])

  useEffect(() => {
    if (view === 'list' && !listResult) return read(signal => fetchZaohuaHerbs(criteria, signal), result => setList({ revision, criteria, result }))
  }, [view, criteria, revision, listResult])

  useEffect(() => {
    if (awaitingDetail) return read(signal => fetchZaohuaHerb(itemId, signal), result => setDetail({ id: itemId, revision, result }))
  }, [itemId, revision, awaitingDetail])

  const first = view === 'list' ? listItems[0] : matrixItems.reduce<ZaohuaHerb | undefined>((best, item) =>
    !best || item.display_order < best.display_order ? item : best, undefined)
  return {
    meta: metaResult,
    matrix: matrixResult,
    list: listResult,
    selected: itemId ? listed ?? detailData : first,
    detailError: detailResult && 'error' in detailResult && !listed ? detailResult.error : '',
    awaitingDetail,
  }
}

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  fetchAllEastmoneyTradeRecords, fetchLatestEastmoneyAssetSnapshot, fetchLatestEastmoneyPositions,
  refreshEastmoneySheetWorkbook, type EastmoneySheetWorkbook,
} from '@/api/eastmoney'
import { useCatalogAction } from '@/components/catalog/useCatalogAction'
import { useCatalogResource } from '@/components/catalog/useCatalogResource'
import { buildBatchProfileModel, buildBatchSecurityOptions, getDefaultBatchSecurityKey } from './batchProfileModel'
import { quoteStatus, useSyncQuotes } from './useSyncQuotes'

async function loadPositions(signal: AbortSignal) {
  const [trades, positions] = await Promise.all([
    fetchAllEastmoneyTradeRecords(signal), fetchLatestEastmoneyPositions(signal),
  ])
  return { trades, positions: positions.items }
}

export function useSyncData() {
  const asset = useCatalogResource(fetchLatestEastmoneyAssetSnapshot)
  const holdings = useCatalogResource(loadPositions)
  const { quotes, refreshing, error: quoteError, refresh: refreshQuotes } = useSyncQuotes()
  const [securityKey, setSecurityKey] = useState('')
  const [workbook, setWorkbook] = useState<{ data: EastmoneySheetWorkbook; revision: number } | null>(null)
  const revision = useRef(0)
  const { run: runWorkbookRefresh, busy: loadingWorkbook, error: workbookError } = useCatalogAction()

  const options = useMemo(() => holdings.data
    ? buildBatchSecurityOptions(holdings.data.trades, holdings.data.positions) : [], [holdings.data])
  const selected = options.find(item => item.key === securityKey)?.key ?? getDefaultBatchSecurityKey(options)
  const profile = useMemo(() => holdings.data
    ? buildBatchProfileModel(selected, options, holdings.data.trades, holdings.data.positions, quotes) : null,
  [holdings.data, options, selected, quotes])

  const applyWorkbook = useCallback((data: EastmoneySheetWorkbook | undefined) => {
    if (!data?.workbook || !Array.isArray(data.sheets)) return false
    revision.current += 1
    setWorkbook({ data, revision: revision.current })
    return true
  }, [])

  const refreshWorkbook = useCallback(() => runWorkbookRefresh(async signal => {
    const requestedAt = revision.current
    const data = await refreshEastmoneySheetWorkbook(signal)
    if (!signal.aborted && revision.current === requestedAt) applyWorkbook(data)
  }), [applyWorkbook, runWorkbookRefresh])

  useEffect(() => { void refreshWorkbook() }, [refreshWorkbook])

  function refreshAfterWrite(data: EastmoneySheetWorkbook | undefined) {
    if (!applyWorkbook(data)) void refreshWorkbook()
    asset.retry()
    holdings.retry()
    void refreshQuotes()
  }

  return {
    asset, holdings, options, selected, setSecurityKey, profile,
    quoteText: quoteStatus(profile, refreshing, quoteError),
    workbook, loadingWorkbook, workbookError, refreshWorkbook, refreshAfterWrite,
  }
}

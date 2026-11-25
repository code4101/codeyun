import React, { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react'
import {
  collectFanxiuMagicTreasureHall, getFanxiuMagicTreasureHall, type FanxiuMagicTreasureHallSnapshot,
} from '@/api/fanxiu/inventory'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import { useCatalogAction } from '@/components/catalog/useCatalogAction'
import { useCatalogPaneHeight } from '@/components/catalog/useCatalogPaneHeight'
import { useCatalogResource } from '@/components/catalog/useCatalogResource'
import type { ReactRouteServices } from '@/router/reactRoute'
import { shouldAutoCollectInventorySnapshot } from '../components/inventorySnapshotStatus'
import { TreasureDetails } from './TreasureDetails'
import { TreasureTable } from './TreasureTable'
import { filterTreasures, listTreasures } from './treasurePresentation'
import './magicTreasureHall.css'

function availableHeight(viewport: number) { return Math.max(520, viewport - 170) }

export default function MagicTreasureHallRoute({ account }: ReactRouteServices) {
  const { user } = useSyncExternalStore(account.subscribe, account.getSnapshot)
  const canCollect = Boolean(user && (user.is_superuser || user.username === '凡修手游'))
  return <MagicTreasureHall key={account.getGeneration()} canCollect={canCollect} />
}

function MagicTreasureHall({ canCollect }: { canCollect: boolean }) {
  const load = useCatalogResource(getFanxiuMagicTreasureHall)
  const collection = useCatalogAction()
  const { run } = collection
  const [collectedSnapshot, setCollectedSnapshot] = useState<FanxiuMagicTreasureHallSnapshot | null>(null)
  const snapshot = collectedSnapshot ?? load.data
  const autoCollectChecked = useRef(false)
  const [keyword, setKeyword] = useState('')
  const [selectedId, setSelectedId] = useState('')
  const pane = useCatalogPaneHeight({
    storageKey: 'fanxiu:magic-treasure-hall:list-pane-height:v3',
    minimum: 220,
    adaptiveHeight: viewport => Math.max(250, Math.min(430, Math.floor(availableHeight(viewport) * .48))),
    maximumHeight: viewport => Math.max(300, availableHeight(viewport) - 260),
  })

  const collect = useCallback(async (signal: AbortSignal) => {
    const result = await collectFanxiuMagicTreasureHall(signal)
    if (!signal.aborted) setCollectedSnapshot(result)
    return result
  }, [])

  useEffect(() => {
    if (!canCollect || !snapshot || autoCollectChecked.current) return
    autoCollectChecked.current = true
    if (shouldAutoCollectInventorySnapshot(snapshot.runtime_updated_at)) {
      void run(async signal => {
        try { await collect(signal) } catch { /* Keep the last available data. */ }
      })
    }
  }, [canCollect, snapshot, run, collect])

  const all = useMemo(() => snapshot ? listTreasures(snapshot) : [], [snapshot])
  const visible = useMemo(() => filterTreasures(all, keyword), [all, keyword])
  const selected = all.find(item => item.id === selectedId) ?? visible[0]
  useEffect(() => {
    // Keep the first selection after the initial list and later snapshot refreshes.
    setSelectedId(id => all.some(item => item.id === id) ? id : (visible[0]?.id ?? ''))
  }, [all, visible])

  const timestamp = Number(snapshot?.runtime_updated_at || 0)
  const updatedLabel = timestamp ? new Date(timestamp * 1000).toLocaleString('zh-CN', { hour12: false })
    : snapshot?.runtime_error || '尚未从游戏实时更新'

  function updateFromGame() {
    if (!canCollect || load.loading) return
    autoCollectChecked.current = true
    void run(async signal => {
      const updated = await collect(signal)
      return `已从游戏更新 ${updated.runtime_item_count} 件法宝`
    })
  }

  return <section className="magic-treasure-page" aria-label="法宝殿">
    <header className="page-toolbar">
      <div className="heading">
        <h1>法宝殿</h1><span className="count">{all.length} 件</span>
        <span className="updated">数据：{updatedLabel}</span>
      </div>
      <div className="toolbar-actions">
        <input type="search" className="search-input" placeholder="搜索名称或效果" aria-label="搜索名称或效果"
          value={keyword} onChange={event => setKeyword(event.currentTarget.value)} />
        <button type="button" onClick={updateFromGame} disabled={!canCollect || load.loading || collection.busy}
          title={canCollect ? undefined : '凡修手游账号或管理员可从游戏更新'}>从游戏更新</button>
      </div>
    </header>
    {load.error && <p className="status" role="alert">{load.error} <button type="button" onClick={load.retry}>重试</button></p>}
    {collection.error && <p className="status" role="alert">{collection.error}</p>}
    {(collection.busy || collection.notice) && <p className="status" role="status">
      {collection.busy ? '正在从游戏更新…' : collection.notice}
    </p>}
    <CatalogViewport label="法宝列表" className="list-pane" style={{ height: pane.height }}>
      {visible.length > 0 ? <TreasureTable items={visible} selected={selected?.id} select={setSelectedId} />
        : load.loading ? <p className="empty" role="status">正在读取法宝数据…</p>
          : !load.error && <p className="empty">{all.length ? '没有匹配的法宝' : '数据库中暂无数据'}</p>}
    </CatalogViewport>
    <div role="separator" aria-label="法宝列表高度" aria-orientation="horizontal" tabIndex={0}
      className="resize-handle" {...pane.separator}><span /></div>
    <CatalogViewport label="法宝详情" className="detail-pane">
      {selected ? <TreasureDetails item={selected} /> : <p className="empty">选择一件法宝查看效果</p>}
    </CatalogViewport>
  </section>
}

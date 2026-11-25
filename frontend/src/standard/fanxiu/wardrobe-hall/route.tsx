import React, { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore, type CSSProperties } from 'react'
import {
  collectFanxiuWardrobeHall, getFanxiuWardrobeHall, type FanxiuWardrobeHallSnapshot, type FanxiuWardrobeItem,
} from '@/api/fanxiu/inventory'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import { useCatalogAction } from '@/components/catalog/useCatalogAction'
import { useCatalogPaneHeight } from '@/components/catalog/useCatalogPaneHeight'
import { useCatalogResource } from '@/components/catalog/useCatalogResource'
import type { ReactRouteServices } from '@/router/reactRoute'
import { shouldAutoCollectInventorySnapshot } from '../components/inventorySnapshotStatus'
import { renderFanxiuPlainRichText, renderFanxiuTaggedRichText } from '../resourceRenderer'
import './wardrobeHall.css'

const sections = [
  { key: 'shizhuang', label: '时装' },
  { key: 'wuqi', label: '武器' },
  { key: 'huanshen', label: '环身' },
  { key: 'beishi', label: '背饰' },
  { key: 'yuqi', label: '御器' },
] as const

function paneBounds(viewport: number) {
  const available = Math.max(520, viewport - 170)
  return { adaptiveHeight: Math.max(250, Math.min(430, Math.floor(available * 0.48))), maximumHeight: Math.max(300, available - 260) }
}

function compareItems(left: FanxiuWardrobeItem, right: FanxiuWardrobeItem) {
  return Number(right.owned) - Number(left.owned)
    || Number(right.quality || 0) - Number(left.quality || 0)
    || Number(right.rank || 0) - Number(left.rank || 0)
    || left.name.localeCompare(right.name, 'zh-CN')
}

function qualityColor(item: FanxiuWardrobeItem) {
  const color = String(item.catalog_quality_color || '').replace(/^#/, '')
  return /^[0-9a-f]{6}$/i.test(color) ? `#${color}` : 'var(--el-text-color-regular, #606266)'
}

function WardrobeText({ value, preserveColors }: { value: string; preserveColors?: boolean }) {
  const html = preserveColors ? renderFanxiuTaggedRichText(value, { tone: 'light' }) : renderFanxiuPlainRichText(value)
  return <div className="fanxiu-rendered-text" dangerouslySetInnerHTML={{ __html: html }} />
}

function WardrobeDetails({ item }: { item: FanxiuWardrobeItem }) {
  return <>
    <header className="wardrobe-detail-heading">
      <h2>{item.name}</h2>
      {item.catalog_quality_name && <span style={{ color: qualityColor(item) }}>{item.catalog_quality_name}</span>}
      <span>{item.category} · {item.owned ? `${item.rank}阶` : '未拥有'}</span>
    </header>
    <div className="wardrobe-runtime-facts">
      <span>Fashion ID {item.fashion_id}</span>
      <span>道具 ID {item.item_id || '—'}</span>
      <span>最高 {item.max_level || '—'} 阶</span>
      {item.dress && <span>当前穿戴</span>}
    </div>
    {item.catalog_description && <section className="wardrobe-effect">
      <h3>完整效果</h3>
      <WardrobeText value={item.catalog_description} preserveColors />
    </section>}
    {item.catalog_effect_description && <section className="wardrobe-effect">
      <h3>使用效果</h3>
      <WardrobeText value={item.catalog_effect_description} preserveColors />
    </section>}
    {(item.main_use || item.acquisition) && <section className="wardrobe-effect">
      <h3>已有说明</h3>
      {item.main_use && <WardrobeText value={item.main_use} />}
      {item.acquisition && <div className="wardrobe-acquisition">
        <span>获取：</span><WardrobeText value={item.acquisition} />
      </div>}
    </section>}
  </>
}

export default function WardrobeHallRoute({ account }: ReactRouteServices) {
  const { user } = useSyncExternalStore(account.subscribe, account.getSnapshot)
  const canCollect = Boolean(user && (user.is_superuser || user.username === '凡修手游'))
  return <WardrobeHall key={account.getGeneration()} canCollect={canCollect} />
}

function WardrobeHall({ canCollect }: { canCollect: boolean }) {
  const load = useCatalogResource(getFanxiuWardrobeHall)
  const collection = useCatalogAction()
  const { run } = collection
  const [collectedSnapshot, setCollectedSnapshot] = useState<FanxiuWardrobeHallSnapshot | null>(null)
  const snapshot = collectedSnapshot ?? load.data
  const loadError = snapshot ? '' : load.error
  const autoCollectChecked = useRef(false)
  const [keyword, setKeyword] = useState('')
  const [category, setCategory] = useState('')
  const [selectedId, setSelectedId] = useState('')
  const pane = useCatalogPaneHeight({
    storageKey: 'fanxiu:wardrobe-hall:list-pane-height:v2',
    minimum: 220,
    adaptiveHeight: viewport => paneBounds(viewport).adaptiveHeight,
    maximumHeight: viewport => paneBounds(viewport).maximumHeight,
  })

  const collect = useCallback(async (signal: AbortSignal) => {
    const updated = await collectFanxiuWardrobeHall()
    if (!signal.aborted) setCollectedSnapshot(updated)
    return updated
  }, [])

  useEffect(() => {
    if (!canCollect || !snapshot || autoCollectChecked.current) return
    autoCollectChecked.current = true
    if (shouldAutoCollectInventorySnapshot(snapshot.runtime_updated_at)) {
      void run(async signal => {
        try { await collect(signal) } catch { /* Automatic refresh leaves the existing snapshot in place. */ }
      })
    }
  }, [canCollect, collect, run, snapshot])

  const allItems = useMemo(() => snapshot ? sections.flatMap(({ key }) => snapshot[key] ?? []).sort(compareItems) : [], [snapshot])
  const query = keyword.trim().toLocaleLowerCase()
  const visibleItems = allItems
    .filter(item => !category || item.category === category)
    .filter(item => !query || [
      item.name, item.category, item.catalog_description, item.catalog_effect_description, item.main_use, item.acquisition,
    ].some(value => String(value || '').toLocaleLowerCase().includes(query)))
  const selected = visibleItems.find(item => item.id === selectedId) ?? visibleItems[0]
  // Keep the first visible item selected when the filters or snapshot remove the current row.
  if (selectedId !== (selected?.id ?? '')) setSelectedId(selected?.id ?? '')

  const timestamp = Number(snapshot?.runtime_updated_at || 0)
  const updatedLabel = timestamp ? new Date(timestamp * 1000).toLocaleString('zh-CN', { hour12: false })
    : snapshot?.runtime_error || '尚未从游戏实时更新'

  function collectManually() {
    if (!canCollect || load.loading) return
    autoCollectChecked.current = true
    void run(async signal => {
      const updated = await collect(signal)
      return `已从游戏更新 ${updated.runtime_item_count} 件衣装，其中已拥有 ${updated.runtime_owned_count} 件`
    })
  }

  return <section className="wardrobe-hall" aria-label="衣装阁">
    <header className="wardrobe-toolbar">
      <div className="wardrobe-heading">
        <h1>衣装阁</h1>
        <span>{allItems.length} 件 / 已拥有 {snapshot?.runtime_owned_count || 0} 件</span>
        <span>数据：{updatedLabel}</span>
      </div>
      <div className="wardrobe-actions">
        <select aria-label="分类" value={category} onChange={event => setCategory(event.target.value)}>
          <option value="">全部分类</option>
          {sections.map(section => <option key={section.key} value={section.label}>{section.label}</option>)}
        </select>
        <input type="search" aria-label="搜索名称或效果" placeholder="搜索名称或效果" value={keyword}
          onChange={event => setKeyword(event.target.value)} />
        <button type="button" className="wardrobe-refresh" onClick={collectManually}
          disabled={!canCollect || load.loading || collection.busy}
          title={canCollect ? undefined : '凡修手游账号或管理员可从游戏更新'}>从游戏更新</button>
      </div>
    </header>

    {loadError && <p className="wardrobe-status" role="alert">{loadError} <button type="button" onClick={load.retry}>重试</button></p>}
    {collection.error && <p className="wardrobe-status" role="alert">{collection.error}</p>}
    {(collection.busy || collection.notice) && <p className="wardrobe-status" role="status">
      {collection.busy ? '正在从游戏更新…' : collection.notice}
    </p>}

    <div className="wardrobe-list" style={{ height: pane.height }} aria-busy={load.loading}>
      <CatalogViewport label="衣装列表" className="wardrobe-list-scroll">
        {visibleItems.length > 0 ? <table aria-label="衣装">
          <thead><tr><th scope="col">编号</th><th scope="col">衣装</th><th scope="col">分类</th>
            <th scope="col">状态</th><th scope="col">阶数</th></tr></thead>
          <tbody>{visibleItems.map((item, index) => <tr key={item.id} data-unowned={!item.owned}
            data-current={item.id === selected?.id} onClick={() => setSelectedId(item.id)}>
            <td>{index + 1}</td>
            <td><button type="button" className="wardrobe-item-name" title={item.name}
              aria-pressed={item.id === selected?.id}
              style={{ '--wardrobe-quality-color': qualityColor(item) } as CSSProperties}>{item.name}</button></td>
            <td>{item.category}</td><td>{item.owned ? '已拥有' : '未拥有'}</td>
            <td>{item.rank} / {item.max_level || '—'}</td>
          </tr>)}</tbody>
        </table> : !loadError && <p className="wardrobe-empty" role="status">
          {load.loading ? '正在读取衣装数据…' : allItems.length ? '没有匹配的衣装' : '数据库中还没有衣装数据，请从游戏更新'}
        </p>}
      </CatalogViewport>
    </div>

    <div className="wardrobe-separator" role="separator" aria-orientation="horizontal" aria-label="衣装列表高度"
      title="拖动调整列表高度" tabIndex={0} {...pane.separator}><span /></div>

    <CatalogViewport label="衣装详情" className="wardrobe-detail">
      {selected ? <WardrobeDetails item={selected} /> : <p className="wardrobe-empty">选择一件衣装查看效果</p>}
    </CatalogViewport>
  </section>
}

import React, { useState, useSyncExternalStore } from 'react'
import { fetchGuigubahuangGuide } from '@/api/guigubahuang'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import { useCatalogResource } from '@/components/catalog/useCatalogResource'
import type { ReactRouteServices } from '@/router/reactRoute'
import { WudaoGuide } from './WudaoGuide'
import { ShrineGuide } from './ShrineGuide'
import './guide.css'

const tabKey = 'guigubahuang:guide:tab'
const tabs = [{ value: 'wudao', label: '悟道' }, { value: 'xian-ci', label: '仙祠' }] as const
type Tab = typeof tabs[number]['value']

export default function GuigubahuangGuide({ account }: ReactRouteServices) {
  useSyncExternalStore(account.subscribe, account.getSnapshot)
  return <GuideWorkspace key={account.getGeneration()} />
}

function GuideWorkspace() {
  const [active, setActive] = useState<Tab>(() => {
    try { return localStorage.getItem(tabKey) === 'xian-ci' ? 'xian-ci' : 'wudao' } catch { return 'wudao' }
  })
  const { data, loading, error, retry } = useCatalogResource(fetchGuigubahuangGuide)

  function selectTab(tab: Tab) {
    setActive(tab)
    try { localStorage.setItem(tabKey, tab) } catch { /* Keep the selection for this visit. */ }
  }

  return <CatalogViewport label="修炼攻略" className="guigubahuang-guide">
    <header className="page-head">
      <div><h1>鬼谷八荒 · 修炼攻略</h1>
        {data && <p>本机 Build {data.source.build_id} 只读配置整理 · {data.source.verified_at}</p>}</div>
      <div className="guide-tabs" role="group" aria-label="攻略分类">
        {tabs.map(tab => <button key={tab.value} type="button" aria-pressed={tab.value === active}
          onClick={() => selectTab(tab.value)}>{tab.label}</button>)}
      </div>
    </header>
    {loading && <p role="status">正在读取攻略…</p>}
    {error && <p role="alert">{error} <button type="button" onClick={retry}>重试</button></p>}
    {data && <>
      <div hidden={active !== 'wudao'}><WudaoGuide guide={data.wudao} /></div>
      <div hidden={active !== 'xian-ci'}><ShrineGuide guide={data.xian_ci} /></div>
    </>}
  </CatalogViewport>
}

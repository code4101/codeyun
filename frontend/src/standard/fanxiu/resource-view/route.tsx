import React, { useEffect, useState, useSyncExternalStore, type MouseEvent } from 'react'
import { errorMessage } from '@/api/httpErrors'
import { getFanxiuWikiLinkTargets } from '@/api/fanxiu/wiki'
import { RouteLink } from '@/router/RouteLink'
import type { ReactRouteServices } from '@/router/reactRoute'
import { FanxiuResourceHover } from '../FanxiuResourceHover'
import { buildFanxiuLinkTargetGroups } from '../resourceRenderer'
import { ResourceDetailPanel } from './ResourceDetailPanel'
import { parseResourceType, readResourceCard, resourceLabels, resourceLinkTexts, type ResourceCard, type ResourceType } from './resourceDetail'
import './resourceDetail.css'

type Account = ReactRouteServices['account']
type Navigation = ReactRouteServices['navigation']
type CardLoad = { status: 'loading' } | { status: 'error'; message: string } | { status: 'ready'; card: ResourceCard }

export default function FanxiuResourceRoute({ account, navigation, route }: ReactRouteServices) {
  const generation = useSyncExternalStore(account.subscribe, account.getGeneration)
  const type = parseResourceType(route.params.resourceType)
  const id = typeof route.params.resourceId === 'string' ? route.params.resourceId.trim() : ''
  return <ResourceDetail key={JSON.stringify([generation, type, id])} {...{ type, id, account, generation, navigation }} />
}

function ResourceDetail({ type, id, account, generation, navigation }: {
  type: ResourceType | null; id: string; account: Account; generation: number; navigation: Navigation
}) {
  const [result, setResult] = useState<CardLoad>(() => type && id
    ? { status: 'loading' } : { status: 'error', message: '资源链接无效' })
  const [links, setLinks] = useState(() => buildFanxiuLinkTargetGroups([]))
  const [scope, setScope] = useState<HTMLElement | null>(null)
  const label = type ? resourceLabels[type] : '凡修资源'
  const wikiQuery = new URLSearchParams({ tab: type || 'item' })
  if (id) wikiQuery.set('id', id)

  useEffect(() => {
    if (!type || !id) return
    let disposed = false
    const active = () => !disposed && account.getGeneration() === generation
    void readResourceCard(type, id).then(card => {
      if (!active()) return
      if (!card) throw new Error('未找到凡修资源')
      setResult({ status: 'ready', card })
      const texts = resourceLinkTexts(card)
      if (!texts.length) return
      // The stored resource is readable while link enrichment is pending.
      void getFanxiuWikiLinkTargets({ texts, limit: 120 }).then(({ items }) => {
        if (active()) setLinks(buildFanxiuLinkTargetGroups(items))
      }).catch(() => { /* The existing text remains usable. */ })
    }).catch(error => {
      if (active()) setResult({ status: 'error', message: errorMessage(error) || '读取凡修资源失败' })
    })
    return () => { disposed = true }
  }, [type, id, account, generation])

  const name = result.status === 'ready' ? String(result.card.name || '').trim() : ''
  useEffect(() => {
    if (!name) return
    const previous = document.title
    const title = `${name} - CodeYun`
    document.title = title
    return () => { if (document.title === title) document.title = previous }
  }, [name])

  function followInlineResource(event: MouseEvent<HTMLElement>) {
    if (event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return
    if (!(event.target instanceof Element)) return
    const href = event.target.closest('a[data-fanxiu-resource-link="1"]')?.getAttribute('href')
    if (!href?.startsWith('/fanxiu-resource/')) return
    event.preventDefault()
    navigation.push(href)
  }

  return <main className="fanxiu-resource-page" ref={setScope} onClick={followInlineResource} aria-busy={result.status === 'loading'}>
    <RouteLink className="resource-back-link" navigation={navigation} to={`/fanxiu/wiki?ui=1&${wikiQuery}`}
      title="返回凡修图鉴" aria-label="返回凡修图鉴">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
        <path d="m15 5-7 7 7 7" />
      </svg>
    </RouteLink>
    {result.status === 'loading' && <p className="resource-empty" role="status">正在加载资源…</p>}
    {result.status === 'error' && <section className="resource-empty" role="alert">
      <h1>{result.message}</h1>
      <p>{label} · ID {id || '-'}</p>
    </section>}
    {result.status === 'ready' && type && <ResourceDetailPanel card={result.card} {...{ type, label, id, links, navigation }} />}
    <FanxiuResourceHover scope={scope} />
  </main>
}

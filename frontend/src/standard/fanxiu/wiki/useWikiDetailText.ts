import { useEffect, useState } from 'react'
import { getFanxiuWikiLinkTargets } from '@/api/fanxiu/wiki'
import type { ReactRouteServices } from '@/router/reactRoute'
import { buildFanxiuLinkTargetGroups, cleanFanxiuDisplayText, cleanFanxiuPreview, renderFanxiuTaggedRichText,
  type FanxiuResourceLinkTarget } from '../resourceRenderer'
import { normalizeWikiSearch } from './NativeCatalogSearch'
import './wikiDetailText.css'

export function useWikiDetailText(account: ReactRouteServices['account'], values: Array<string | undefined>,
  localTargets: FanxiuResourceLinkTarget[] = []) {
  const texts = [...new Set(values.map(value => normalizeWikiSearch(cleanFanxiuDisplayText(value)))
    .filter(text => text.length >= 2).map(text => text.slice(0, 1200)))].slice(0, 40)
  const key = JSON.stringify(texts)
  const [result, setResult] = useState<{ key: string; targets: FanxiuResourceLinkTarget[] }>()
  useEffect(() => {
    if (!texts.length) return
    let cancelled = false
    const generation = account.getGeneration()
    void getFanxiuWikiLinkTargets({ texts, limit: 400 }).then(({ items }) => {
      if (cancelled || account.getGeneration() !== generation) return
      setResult({ key, targets: items ?? [] })
    }).catch(() => { /* Keep the text readable when link enrichment is unavailable. */ })
    return () => { cancelled = true }
  }, [key, account])
  const targets = [...(result?.key === key ? result.targets : []), ...localTargets].filter(item => {
    const alias = cleanFanxiuPreview(item.alias)
    return alias.length >= 2 && alias !== '攻击' && String(item.id ?? '').trim()
  })
  const linkTargetGroups = buildFanxiuLinkTargetGroups(targets)
  return (value?: string, tone: 'light' | 'dark' = 'light') => renderFanxiuTaggedRichText(value, { tone, linkTargetGroups })
}

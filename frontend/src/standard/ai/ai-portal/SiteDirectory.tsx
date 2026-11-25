import React, { useMemo, useState } from 'react'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import { siteHostname, siteInitials, type AiPortalEmbedStatus, type AiPortalSite } from './sites'

export const embedLabel: Record<AiPortalEmbedStatus, string> = { ok: '可嵌入', unknown: '未验证', blocked: '禁止嵌套' }

export function SiteDirectory({ sites, activeId, onSelect, onRemove }: {
  sites: AiPortalSite[]; activeId: string; onSelect: (id: string) => void; onRemove: (site: AiPortalSite) => void
}) {
  const [search, setSearch] = useState('')
  const groups = useMemo(() => {
    const keyword = search.trim().toLowerCase()
    const grouped = new Map<string, AiPortalSite[]>()
    for (const site of sites) {
      if (keyword && !`${site.name} ${site.url}`.toLowerCase().includes(keyword)) continue
      const group = grouped.get(site.group)
      if (group) group.push(site)
      else grouped.set(site.group, [site])
    }
    return [...grouped]
  }, [search, sites])

  return <aside className="site-rail" aria-label="站点目录">
    <input type="search" className="site-search" aria-label="搜索站点" value={search} placeholder="搜索站点"
      onChange={event => setSearch(event.target.value)} />
    <CatalogViewport className="site-scroll" label="站点列表">
      <div>{groups.map(([name, entries]) => <section className="site-group" key={name} aria-label={name}>
        <h2 className="site-group-title">{name}</h2>
        {entries.map(site => <div className={`site-row${site.id === activeId ? ' is-active' : ''}`} key={site.id}>
          <button type="button" className="site-item" aria-pressed={site.id === activeId} onClick={() => onSelect(site.id)}>
            <span className="site-badge" aria-hidden="true">{siteInitials(site.name)}</span>
            <span className="site-meta"><span className="site-name">{site.name}</span><span className="site-host">{siteHostname(site.url)}</span></span>
            <span className={`site-dot is-${site.embed}`} role="img" aria-label={embedLabel[site.embed]}
              title={site.note ? `${embedLabel[site.embed]} · ${site.note}` : embedLabel[site.embed]} />
          </button>
          {site.custom && <button type="button" className="site-remove" aria-label={`移除 ${site.name}`} onClick={() => onRemove(site)}>×</button>}
        </div>)}
      </section>)}
      {groups.length === 0 && <p className="no-sites">没有匹配的站点</p>}</div>
    </CatalogViewport>
  </aside>
}

import React, { useEffect, useRef, useState } from 'react'
import { embedLabel } from './SiteDirectory'
import type { AiPortalSite, AiPortalViewMode } from './sites'

export function SiteViewer({ site, mode, forceEmbed, onMode, onForceEmbed, copy }: {
  site: AiPortalSite | undefined; mode: AiPortalViewMode; forceEmbed: boolean
  onMode: (mode: AiPortalViewMode) => void; onForceEmbed: () => void; copy: (url: string) => void
}) {
  const [revision, setRevision] = useState(0)
  const blocked = site?.embed === 'blocked'
  const canFrame = !!site && mode === 'embed' && (!blocked || forceEmbed)

  return <section className="viewer panel-card" aria-label="站点预览">
    <div className="viewer-toolbar">
      <div className="viewer-title">
        <h2 className="viewer-name">{site?.name ?? '未选择站点'}</h2>
        {site && <span className={`viewer-status is-${site.embed}`}>{embedLabel[site.embed]}</span>}
      </div>
      <div className="viewer-actions">
        <div className="mode-switch" role="group" aria-label="打开方式">
          <button type="button" className={`mode-btn${mode === 'embed' ? ' is-active' : ''}`} aria-pressed={mode === 'embed'} onClick={() => onMode('embed')}>嵌入</button>
          <button type="button" className={`mode-btn${mode === 'external' ? ' is-active' : ''}`} aria-pressed={mode === 'external'} onClick={() => onMode('external')}>新窗口</button>
        </div>
        <button type="button" disabled={!canFrame} onClick={() => setRevision(current => current + 1)}>刷新</button>
        <button type="button" disabled={!site} onClick={() => { if (site) copy(site.url) }}>复制链接</button>
        {site && <a className="portal-primary" href={site.url} target="_blank" rel="noopener noreferrer">新窗口打开</a>}
      </div>
    </div>
    {canFrame && site ? <EmbeddedSite key={`${site.id}:${revision}`} site={site} /> : <div className="viewer-stage">
      {site ? <div className="external-panel">
        {blocked && mode === 'embed' ? <p className="external-note">{site.note ?? '站点限制了嵌入'}。可以在新窗口使用。</p>
          : <span className="external-host">{site.url}</span>}
        {blocked && mode === 'embed' && <button type="button" className="embed-retry" onClick={onForceEmbed}>仍要尝试嵌入</button>}
      </div> : <p className="external-panel">从目录选择一个站点</p>}
    </div>}
  </section>
}

function EmbeddedSite({ site }: { site: AiPortalSite }) {
  const loaded = useRef(false)
  const [stalled, setStalled] = useState(false)
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)

  useEffect(() => {
    if (!loaded.current && site.embed !== 'blocked') timer.current = setTimeout(() => setStalled(true), 4500)
    return () => clearTimeout(timer.current)
  }, [site.embed])

  return <>
    {site.embed === 'blocked' && <p className="viewer-alert" role="status">浏览器会执行站点的嵌入限制。可随时在新窗口打开。</p>}
    {site.embed === 'unknown' && !stalled && <p className="viewer-alert" role="status">该站点的嵌入权限未经验证。</p>}
    {stalled && <p className="viewer-alert" role="status">加载较慢。可刷新或在新窗口打开。</p>}
    <div className="viewer-stage">
      <iframe className="portal-frame" title={site.name} src={site.url}
        allow="clipboard-read; clipboard-write; fullscreen; microphone; camera; geolocation"
        onLoad={() => { loaded.current = true; clearTimeout(timer.current); setStalled(false) }} />
    </div>
  </>
}

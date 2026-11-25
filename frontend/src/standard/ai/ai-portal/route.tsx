import React, { useEffect, useMemo, useRef, useState } from 'react'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import { copyTextToClipboard } from '@/utils/codeyunLinks'
import { AddSiteDialog, RemoveSiteDialog } from './PortalDialogs'
import { SiteDirectory } from './SiteDirectory'
import { SiteViewer } from './SiteViewer'
import { AI_PORTAL_PRESET_SITES, loadActiveSiteId, loadCustomSites, loadViewMode,
  saveActiveSiteId, saveCustomSites, saveViewMode, type AiPortalSite, type AiPortalViewMode } from './sites'
import './portal.css'

type Dialog = { kind: 'add' } | { kind: 'remove'; site: AiPortalSite }

export default function AiPortal() {
  const [custom, setCustom] = useState(loadCustomSites)
  const [selectedId, setSelected] = useState(loadActiveSiteId)
  const [mode, setMode] = useState(loadViewMode)
  const [forceEmbed, setForceEmbed] = useState(false)
  const [dialog, setDialog] = useState<Dialog | null>(null)
  const [notice, setNotice] = useState('')
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const sites = useMemo(() => [...AI_PORTAL_PRESET_SITES, ...custom], [custom])
  const active = sites.find(site => site.id === selectedId) ?? sites.find(site => site.embed === 'ok') ?? sites[0]

  useEffect(() => { if (active) saveActiveSiteId(active.id) }, [active])
  useEffect(() => saveViewMode(mode), [mode])
  useEffect(() => () => clearTimeout(timer.current), [])

  function notify(message: string) {
    clearTimeout(timer.current)
    setNotice(message)
    timer.current = setTimeout(() => setNotice(''), 2800)
  }

  function selectSite(id: string | null) {
    if (id === active?.id) return
    setSelected(id)
    setForceEmbed(false)
  }

  function selectMode(next: AiPortalViewMode) {
    if (next === mode) return
    setMode(next)
    setForceEmbed(false)
  }

  function add(site: AiPortalSite) {
    const next = [...custom, site]
    setCustom(next)
    saveCustomSites(next)
    selectSite(site.id)
    selectMode('embed')
    setDialog(null)
    notify('已添加站点')
  }

  function remove(site: AiPortalSite) {
    const next = custom.filter(item => item.id !== site.id)
    setCustom(next)
    saveCustomSites(next)
    if (site.id === active?.id) selectSite(AI_PORTAL_PRESET_SITES[0]?.id ?? null)
    setDialog(null)
  }

  const close = () => setDialog(null)
  return <CatalogViewport className="ai-portal-page" label="AI 门户">
    <main className="portal-shell">
      <header className="page-header"><h1>AI 门户</h1><button type="button" onClick={() => setDialog({ kind: 'add' })}>添加站点</button></header>
      <div className="portal-body">
        <SiteDirectory sites={sites} activeId={active?.id ?? ''} onSelect={selectSite} onRemove={site => setDialog({ kind: 'remove', site })} />
        <SiteViewer site={active} mode={mode} forceEmbed={forceEmbed} onMode={selectMode} onForceEmbed={() => setForceEmbed(true)}
          copy={url => { void copyTextToClipboard(url).then(() => notify('已复制链接'), () => notify('复制失败，请手动复制')) }} />
      </div>
      {notice && <output className="portal-notice" role="status">{notice}</output>}
      {dialog?.kind === 'add' && <AddSiteDialog sites={sites} onAdd={add} onClose={close} />}
      {dialog?.kind === 'remove' && <RemoveSiteDialog site={dialog.site} onConfirm={() => remove(dialog.site)} onClose={close} />}
    </main>
  </CatalogViewport>
}

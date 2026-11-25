import React, { useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { createCustomSite, type AiPortalSite } from './sites'

function PortalDialog({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const dialog = useRef<HTMLDialogElement>(null)
  useLayoutEffect(() => {
    const element = dialog.current
    element?.showModal()
    return () => element?.close()
  }, [])
  return <dialog className="portal-dialog" ref={dialog} aria-label={title}
    onCancel={event => { event.preventDefault(); onClose() }}>
    <h2>{title}</h2>{children}
  </dialog>
}

export function AddSiteDialog({ sites, onAdd, onClose }: {
  sites: AiPortalSite[]; onAdd: (site: AiPortalSite) => void; onClose: () => void
}) {
  const [name, setName] = useState('')
  const [url, setUrl] = useState('')
  const [error, setError] = useState('')

  function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    let site: AiPortalSite
    try { site = createCustomSite(name, url) }
    catch { setError('请输入有效的网址'); return }
    if (sites.some(item => item.url === site.url)) { setError('该站点已在列表中'); return }
    onAdd(site)
  }

  return <PortalDialog title="添加站点" onClose={onClose}>
    <form onSubmit={submit}>
      <label>名称<input autoFocus type="text" value={name} onChange={event => setName(event.target.value)} /></label>
      <label>网址<input type="text" inputMode="url" placeholder="https://example.com" value={url} onChange={event => setUrl(event.target.value)} /></label>
      {error && <p className="portal-error" role="alert">{error}</p>}
      <div className="dialog-actions"><button type="button" onClick={onClose}>取消</button><button type="submit" className="portal-primary">添加</button></div>
    </form>
  </PortalDialog>
}

export function RemoveSiteDialog({ site, onConfirm, onClose }: { site: AiPortalSite; onConfirm: () => void; onClose: () => void }) {
  return <PortalDialog title="移除站点" onClose={onClose}>
    <p>确定移除「{site.name}」吗？</p>
    <div className="dialog-actions"><button type="button" autoFocus onClick={onClose}>取消</button>
      <button type="button" className="portal-primary" onClick={onConfirm}>移除</button></div>
  </PortalDialog>
}

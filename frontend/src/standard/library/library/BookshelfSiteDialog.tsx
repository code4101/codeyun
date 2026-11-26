import React, { useEffect, useId, useRef, useState } from 'react'
import { BookshelfDialog } from './BookshelfDialog'
import { loadCommonSiteLogoBlob, type CommonSite } from './commonSites'

interface SiteDialogModel {
  site: Pick<CommonSite, 'title' | 'url' | 'description' | 'logo_size'>
  editing: boolean
  icon?: string
  onClose: () => void
  save: (site: Omit<CommonSite, 'id'>, logo?: Blob) => string | undefined
}
function parseUrl(value: string) {
  const candidate = value.trim()
  if (!candidate) return
  try {
    const url = new URL(/^https?:\/\//i.test(candidate) ? candidate : `https://${candidate}`)
    if (url.hostname) return url
  } catch { /* Invalid URL stays in the editor. */ }
}

export function BookshelfSiteDialog({ site, editing, icon, onClose, save }: SiteDialogModel) {
  const id = useId()
  const [title, setTitle] = useState(site.title)
  const [url, setUrl] = useState(site.url)
  const [description, setDescription] = useState(site.description ?? '')
  const [size, setSize] = useState(site.logo_size ?? 46)
  const [preview, setPreview] = useState<{ url: string; blob: Blob; origin: string }>()
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const generation = useRef(0)
  const parsed = parseUrl(url)
  const currentPreview = preview?.origin === parsed?.origin ? preview : undefined
  const originalIcon = parsed?.origin === parseUrl(site.url)?.origin ? icon : undefined
  const logo = currentPreview?.url ?? originalIcon
  useEffect(() => () => { if (preview) URL.revokeObjectURL(preview.url) }, [preview])
  useEffect(() => () => { generation.current += 1 }, [])

  async function refresh() {
    if (!parsed) { setError('网址格式不正确'); return }
    const current = ++generation.current
    setLoading(true)
    setError('')
    try {
      const blob = await loadCommonSiteLogoBlob(parsed.href, { refresh: true })
      if (current === generation.current) setPreview({ url: URL.createObjectURL(blob), blob, origin: parsed.origin })
    } catch {
      if (current === generation.current) setError('Logo 获取失败')
    } finally {
      if (current === generation.current) setLoading(false)
    }
  }
  return <BookshelfDialog title={editing ? '编辑网站链接' : '新建网站链接'} width={460} error={error} onClose={onClose} actions={<>
    <button type="button" onClick={onClose}>取消</button>
    <button type="submit" form={id} className="primary">保存</button>
  </>}>
    <form id={id} className="bookshelf-dialog-form" onSubmit={event => {
      event.preventDefault()
      if (!parsed) { setError('网址格式不正确'); return }
      const failure = save({ title: title.trim(), url: parsed.href, description: description.trim(), logo_size: size }, currentPreview?.blob)
      if (failure) setError(failure)
    }}>
      <div className="bookshelf-dialog-field">
        <span>Logo</span><span className="bookshelf-logo-preview">{logo ? <img src={logo} alt="" /> : '站'}</span>
        <button type="button" disabled={loading} onClick={() => void refresh()}>{loading ? '正在获取…' : '重新获取'}</button>
      </div>
      <label>标题<input value={title} placeholder="可留空" onChange={event => setTitle(event.currentTarget.value)} /></label>
      <label>链接<input value={url} onChange={event => { setUrl(event.currentTarget.value); setError('') }} /></label>
      <label>备注<input value={description} onChange={event => setDescription(event.currentTarget.value)} /></label>
      <label>Logo 大小<input type="range" min="24" max="96" step="2" value={size}
        onChange={event => setSize(Number(event.currentTarget.value))} /><output>{size} px</output></label>
    </form>
  </BookshelfDialog>
}

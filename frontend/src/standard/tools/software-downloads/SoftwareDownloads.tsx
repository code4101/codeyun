import React, { useEffect, useRef, useState } from 'react'
import { detectOperatingSystem, groupSoftware, recommendedBundle, type SoftwareBundle } from './catalog'
import styles from './softwareDownloads.module.css'

export interface SoftwareDownloadsApi {
  fetchCatalog(signal: AbortSignal): Promise<SoftwareBundle[]>
  authorizeDownload(signal: AbortSignal): Promise<void>
}

export default function SoftwareDownloads({ fetchCatalog, authorizeDownload }: SoftwareDownloadsApi) {
  const [system] = useState(() => detectOperatingSystem(navigator.userAgent, navigator.platform, navigator.maxTouchPoints))
  const [items, setItems] = useState<SoftwareBundle[]>([])
  const [selected, setSelected] = useState<Record<string, string>>({})
  const [attempt, setAttempt] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [downloading, setDownloading] = useState<{ bundleId: string; filename: string } | null>(null)
  const downloadRequest = useRef<AbortController | null>(null)

  useEffect(() => {
    const request = new AbortController()
    setLoading(true)
    setError('')
    void fetchCatalog(request.signal).then(items => {
      if (!request.signal.aborted) setItems(items)
    }).catch(() => {
      if (!request.signal.aborted) setError('加载失败，请确认超管登录状态后重试。')
    }).finally(() => {
      if (!request.signal.aborted) setLoading(false)
    })
    return () => request.abort()
  }, [fetchCatalog, attempt])

  useEffect(() => () => downloadRequest.current?.abort(), [])

  async function download(bundle: SoftwareBundle, filename: string) {
    if (downloadRequest.current) return
    const request = new AbortController()
    downloadRequest.current = request
    setDownloading({ bundleId: bundle.id, filename })
    setError('')
    try {
      // The browser streams the file using the short-lived HttpOnly cookie.
      await authorizeDownload(request.signal)
      if (request.signal.aborted) return
      const link = document.createElement('a')
      link.href = `/api/admin-downloads/${encodeURIComponent(bundle.id)}/files/${encodeURIComponent(filename)}`
      link.download = filename
      document.body.append(link)
      try { link.click() } finally { link.remove() }
    } catch {
      if (!request.signal.aborted) setError('下载失败，请确认超管登录状态后重试。')
    } finally {
      downloadRequest.current = null
      if (!request.signal.aborted) setDownloading(null)
    }
  }

  const software = groupSoftware(items)
  return (
    <section className={styles.page}>
      <header className={styles.header}>
        <div>
          <h1>软件工具下载</h1>
          <p>常用工具与预配置软件包</p>
        </div>
        <span className={styles.badge}>仅超管可见与下载</span>
      </header>
      {error && (
        <div className={styles.error}>
          <p role="alert">{error}</p>
          <button type="button" onClick={() => setAttempt(value => value + 1)}>重新加载</button>
        </div>
      )}
      {loading ? <p role="status">正在加载软件…</p> : !software.length && !error && <p>暂未发布软件包</p>}
      <div className={styles.grid} aria-busy={loading}>
        {software.map(app => {
          const recommended = recommendedBundle(app.bundles, system)
          const active = app.bundles.find(bundle => bundle.id === selected[app.name]) ?? recommended
          return (
            <article key={app.name}>
              <h2>{app.name}</h2>
              <label className={styles.platform}>
                操作系统
                <select aria-label={`${app.name} 操作系统`} value={active?.id ?? ''}
                  onChange={event => {
                    const bundleId = event.target.value
                    setSelected(previous => ({ ...previous, [app.name]: bundleId }))
                  }}>
                  <option value="" disabled>请选择操作系统</option>
                  {app.bundles.map(bundle => (
                    <option key={bundle.id} value={bundle.id}>
                      {bundle.platform || '通用'}{bundle.version && ` · v${bundle.version}`}
                    </option>
                  ))}
                </select>
              </label>
              <p className={styles.hint}>
                {active && active === recommended ? '已根据当前系统自动选择，可手动切换。' : '请选择适合目标设备的版本。'}
              </p>
              {active && (
                <>
                  <div className={styles.meta}>
                    {active.version && <span>v{active.version}</span>}
                    {active.created_at && <time dateTime={active.created_at}>{new Date(active.created_at).toLocaleDateString('zh-CN')}</time>}
                  </div>
                  <p className={styles.description}>{active.description}</p>
                  {active.files.map(file => (
                    <div className={styles.file} key={file.name}>
                      <strong>{file.name}</strong>
                      <span>{(file.bytes / 1024 / 1024).toFixed(1)} MB</span>
                      <button type="button" className={styles.primary} disabled={downloading !== null}
                        onClick={() => void download(active, file.name)}>
                        {downloading?.bundleId === active.id && downloading.filename === file.name ? '正在准备…' : '下载软件包'}
                      </button>
                      <details><summary>SHA-256 校验值</summary><code>{file.sha256}</code></details>
                    </div>
                  ))}
                </>
              )}
            </article>
          )
        })}
      </div>
    </section>
  )
}

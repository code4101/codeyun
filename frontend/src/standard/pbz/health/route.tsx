import React, { useEffect, useState } from 'react'
import {
  fetchPbzStatus,
  launchPbz,
  setPbzRegen,
  type PbzStatus,
} from '@/api/pbz'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import './health.css'

const MODIFIERS = [
  {
    id: 'health-regen',
    title: '生命回复',
    description: '每 100ms 回复最大生命的 1%。',
  },
] as const

function errorMessage(error: unknown): string {
  const response = (error as { response?: { data?: { detail?: unknown } } })?.response
  const detail = response?.data?.detail
  if (typeof detail === 'string' && detail) return detail
  if (detail && typeof detail === 'object') {
    try { return JSON.stringify(detail) } catch { /* fall through */ }
  }
  if (error instanceof Error && error.message) return error.message
  return '请求失败，请稍后重试'
}

export default function PbzMods() {
  const [status, setStatus] = useState<PbzStatus | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [pollError, setPollError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)

  useEffect(() => {
    let active = true
    const load = async () => {
      try {
        const next = await fetchPbzStatus()
        if (!active) return
        setStatus(next)
        setPollError(null)
      } catch (caught) {
        if (active) setPollError(errorMessage(caught))
      }
    }
    void load()
    const timer = window.setInterval(() => {
      if (!document.hidden) void load()
    }, 1000)
    return () => {
      active = false
      window.clearInterval(timer)
    }
  }, [])

  async function handleLaunch() {
    setBusy('launch')
    setError(null)
    setNotice(null)
    try {
      const result = await launchPbz()
      setStatus(result.status)
      setNotice(result.message)
    } catch (caught) {
      setError(errorMessage(caught))
    } finally {
      setBusy(null)
    }
  }

  async function handleToggle() {
    if (!status) return
    setBusy('regen')
    setError(null)
    setNotice(null)
    try {
      setStatus(await setPbzRegen(!status.enabled))
    } catch (caught) {
      setError(errorMessage(caught))
    } finally {
      setBusy(null)
    }
  }

  const running = Boolean(status?.process.running)
  const enabled = Boolean(status?.enabled)
  const working = busy === 'regen'

  return <CatalogViewport label="影之刃零 修改项" className="pbz-mods">
    <header className="pbz-head">
      <div>
        <h1>影之刃零</h1>
        <p>运行中游戏的修改项，不改动游戏文件。</p>
      </div>
      <div className="pbz-head-actions">
        <span className="pbz-process">{running ? `运行中 · PID ${status?.process.pid}` : '未运行'}</span>
        <button type="button" className="pbz-button primary" onClick={() => void handleLaunch()}
          disabled={busy !== null || running}>
          {running ? '游戏运行中' : busy === 'launch' ? '启动中…' : '启动游戏'}
        </button>
      </div>
    </header>

    {error && <p role="alert" className="pbz-message error">{error}</p>}
    {pollError && <p role="alert" className="pbz-message error">状态刷新失败：{pollError}</p>}
    {notice && <p role="status" className="pbz-message">{notice}</p>}

    {!running && <p className="pbz-muted">启动游戏并进入场景后，可启用修改项。</p>}

    <section className="pbz-modifiers" aria-labelledby="pbz-modifiers-title">
      <h2 id="pbz-modifiers-title">修改项</h2>
      <ul className="pbz-modifier-list">
        {MODIFIERS.map(modifier => <li key={modifier.id} className="pbz-modifier">
          <div className="pbz-modifier-info">
            <span className="pbz-modifier-title" title={modifier.description}>{modifier.title}</span>
            {enabled && <span className="pbz-muted">已生效 · 已回复 {status?.ticks ?? 0} 次</span>}
            {working && !enabled && <span className="pbz-muted">正在定位主角…</span>}
          </div>
          <button type="button" role="switch" aria-checked={enabled} aria-label={modifier.title}
            title={modifier.description}
            className={`pbz-switch${enabled ? ' on' : ''}`}
            onClick={() => void handleToggle()}
            disabled={!running || busy !== null}>
            <span className="pbz-switch-dot" />
          </button>
        </li>)}
      </ul>
      {status?.last_error && <p role="alert" className="pbz-message error">上次错误：{status.last_error}</p>}
    </section>
  </CatalogViewport>
}

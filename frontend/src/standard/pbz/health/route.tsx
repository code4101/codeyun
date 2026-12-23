import React, { useCallback, useEffect, useState } from 'react'
import {
  fetchPbzStatus,
  launchPbz,
  scanPbz,
  selectPbzTarget,
  setPbzRegen,
  type PbzSnapshot,
  type PbzStatus,
} from '@/api/pbz'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import './health.css'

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

function fmt(value: number): string {
  if (!Number.isFinite(value)) return '—'
  return value.toLocaleString('zh-CN', { maximumFractionDigits: 1 })
}

export default function PbzHealth() {
  const [status, setStatus] = useState<PbzStatus | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [pollError, setPollError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)

  const refresh = useCallback(async () => {
    try {
      const next = await fetchPbzStatus()
      setStatus(next)
      setPollError(null)
    } catch (caught) {
      setPollError(errorMessage(caught))
    }
  }, [])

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

  async function handleScan() {
    setBusy('scan')
    setError(null)
    setNotice(null)
    try {
      const next = await scanPbz()
      setStatus(next)
      if (next.candidates.length === 0) {
        setNotice('没有扫描到角色属性对象，请先进入游戏场景后再试。')
      } else if (!next.target) {
        setNotice(`扫描到 ${next.candidates.length} 个候选角色，请在下方选择当前角色。`)
      } else {
        setNotice(`扫描到 ${next.candidates.length} 个候选角色。`)
      }
    } catch (caught) {
      setError(errorMessage(caught))
    } finally {
      setBusy(null)
    }
  }

  async function handleSelect(address: string) {
    setBusy(`target:${address}`)
    setError(null)
    setNotice(null)
    try {
      setStatus(await selectPbzTarget(address))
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
      if (status.enabled) {
        setStatus(await setPbzRegen(false))
      } else {
        const target = status.target
          ?? (status.candidates.length === 1 ? status.candidates[0].address : undefined)
        if (!target) {
          setError('请先在下方扫描并选择当前角色。')
          return
        }
        setStatus(await setPbzRegen(true, target))
      }
    } catch (caught) {
      setError(errorMessage(caught))
    } finally {
      setBusy(null)
    }
  }

  const running = Boolean(status?.process.running)
  const enabled = Boolean(status?.enabled)
  const candidates = status?.candidates ?? []
  const targetSnapshot = status?.target_snapshot ?? null
  const selectedAddress = status?.target ?? null

  return <CatalogViewport label="影之刃零" className="pbz-health">
    <header className="pbz-head">
      <div>
        <h1>影之刃零 · 生命回复</h1>
        <p>开启后每 {status?.interval_ms ?? 100}ms 回复 {status?.percent ?? 1}% 最大生命；只调整运行中进程的生命数值，不修改游戏文件。</p>
      </div>
      <button type="button" className="pbz-button primary" onClick={() => void handleLaunch()}
        disabled={busy !== null || running}>
        {running ? '游戏运行中' : busy === 'launch' ? '启动中…' : '启动游戏'}
      </button>
    </header>

    {error && <p role="alert" className="pbz-message error">{error}</p>}
    {pollError && <p role="alert" className="pbz-message error">状态刷新失败：{pollError}</p>}
    {notice && <p role="status" className="pbz-message">{notice}</p>}

    <section className="pbz-section" aria-labelledby="pbz-status-title">
      <h2 id="pbz-status-title">运行状态</h2>
      <dl className="pbz-status">
        <dt>游戏进程</dt>
        <dd>
          {running
            ? `运行中 · PID ${status?.process.pid}${status?.process.memory_mb ? ` · ${status.process.memory_mb} MB` : ''}`
            : '未运行'}
        </dd>
        <dt>回复开关</dt>
        <dd className="pbz-switch-row">
          <button type="button" role="switch" aria-checked={enabled} aria-label="生命回复开关"
            className={`pbz-switch${enabled ? ' on' : ''}`}
            onClick={() => void handleToggle()}
            disabled={!running || busy !== null}>
            <span className="pbz-switch-dot" />
          </button>
          <span>{enabled ? '已开启' : '已关闭'}</span>
          <span className="pbz-muted">每 {status?.interval_ms ?? 100}ms +{status?.percent ?? 1}% 最大生命</span>
        </dd>
        <dt>当前角色</dt>
        <dd>
          {targetSnapshot
            ? <>等级 {fmt(targetSnapshot.level)} · 生命 {fmt(targetSnapshot.health)} / {fmt(targetSnapshot.health_max)} · 护盾 {fmt(targetSnapshot.shield)} · 攻击 {fmt(targetSnapshot.attack)} <code>{targetSnapshot.address}</code></>
            : '未选择'}
        </dd>
        <dt>运行记录</dt>
        <dd>
          {status?.last_tick_at
            ? `最近生效 ${new Date(status.last_tick_at * 1000).toLocaleTimeString('zh-CN')} · 已回复 ${status.ticks} 次`
            : '尚未生效'}
        </dd>
      </dl>
      {status?.last_error && <p role="alert" className="pbz-message error">上次错误：{status.last_error}</p>}
    </section>

    <section className="pbz-section" aria-labelledby="pbz-target-title">
      <div className="pbz-section-head">
        <div>
          <h2 id="pbz-target-title">角色属性对象</h2>
          {status?.last_scan_at && <span className="pbz-muted">上次扫描 {new Date(status.last_scan_at * 1000).toLocaleTimeString('zh-CN')} · {candidates.length} 个</span>}
        </div>
        <button type="button" className="pbz-button" onClick={() => void handleScan()}
          disabled={!running || busy !== null}>
          {busy === 'scan' ? '扫描中…' : '扫描角色'}
        </button>
      </div>
      {candidates.length === 0
        ? <p className="pbz-muted">{running ? '点击“扫描角色”查找当前运行场景中的角色属性对象。' : '启动游戏并进入场景后扫描角色。'}</p>
        : <table className="pbz-table">
          <thead>
            <tr>
              <th scope="col">选择</th>
              <th scope="col">等级</th>
              <th scope="col">生命</th>
              <th scope="col">生命上限</th>
              <th scope="col">护盾</th>
              <th scope="col">攻击</th>
              <th scope="col">地址</th>
            </tr>
          </thead>
          <tbody>
            {candidates.map(candidate => {
              const selected = selectedAddress === candidate.address
              return <CandidateRow key={candidate.address} candidate={candidate} selected={selected}
                busy={busy === `target:${candidate.address}`} onSelect={() => void handleSelect(candidate.address)} />
            })}
          </tbody>
        </table>}
    </section>
  </CatalogViewport>
}

function CandidateRow({ candidate, selected, busy, onSelect }: {
  candidate: PbzSnapshot
  selected: boolean
  busy: boolean
  onSelect: () => void
}) {
  return <tr className={selected ? 'selected' : ''} aria-selected={selected} onClick={onSelect}>
    <td>
      <button type="button" className="pbz-button small" aria-pressed={selected}
        disabled={busy} onClick={event => { event.stopPropagation(); onSelect() }}>
        {selected ? '已选' : busy ? '选择中…' : '选择'}
      </button>
    </td>
    <td>{fmt(candidate.level)}</td>
    <td>{fmt(candidate.health)}</td>
    <td>{fmt(candidate.health_max)}</td>
    <td>{fmt(candidate.shield)}</td>
    <td>{fmt(candidate.attack)}</td>
    <td><code>{candidate.address}</code></td>
  </tr>
}

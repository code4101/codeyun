import React, { useEffect, useId, useRef, useState, useSyncExternalStore, type KeyboardEvent } from 'react'
import { getMusicToolInfo, type MusicToolInfo } from '@/api/musicTools'
import { useCatalogResource } from '@/components/catalog/useCatalogResource'
import type { ReactRouteServices } from '@/router/reactRoute'
import { InstrumentRegistry } from './InstrumentRegistry'
import type { mountMusicAnalysis } from './mountMusicAnalysis'
import './musicTools.css'

const views = [
  { key: 'workspace', label: '音频解析' },
  { key: 'instruments', label: '乐器资料表' },
] as const

function AnalysisWorkspace({ initialMode, active, toolInfo, id, label }: {
  initialMode: Parameters<typeof mountMusicAnalysis>[1]
  active: boolean
  toolInfo: MusicToolInfo | null
  id: string
  label: string
}) {
  const host = useRef<HTMLDivElement>(null)
  const island = useRef<ReturnType<typeof mountMusicAnalysis> | null>(null)
  const latest = useRef({ active, toolInfo })
  const [loadState, setLoadState] = useState<'loading' | 'ready' | 'failed'>('loading')
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    latest.current = { active, toolInfo }
    island.current?.update(latest.current)
  }, [active, toolInfo])

  useEffect(() => {
    let disposed = false
    void import('./mountMusicAnalysis').then(({ mountMusicAnalysis }) => {
      if (disposed || !host.current) return
      island.current = mountMusicAnalysis(host.current, initialMode, latest.current)
      setLoadState('ready')
    }).catch(error => {
      if (disposed) return
      console.error(error)
      setLoadState('failed')
    })
    return () => {
      disposed = true
      island.current?.dispose()
      island.current = null
    }
  }, [attempt, initialMode])

  return <div className="music-analysis-panel" role="tabpanel" id={id} aria-labelledby={label} hidden={!active}>
    {loadState === 'loading' && <p role="status">正在加载音频解析…</p>}
    {loadState === 'failed' && <p role="alert">音频解析加载失败。 <button type="button" onClick={() => {
      setLoadState('loading')
      setAttempt(value => value + 1)
    }}>重试</button></p>}
    <div className="music-analysis-host" ref={host} />
  </div>
}

function MusicToolsPage({ route }: Pick<ReactRouteServices, 'route'>) {
  const [view, setView] = useState<typeof views[number]['key']>('workspace')
  const [instrumentVisited, setInstrumentVisited] = useState(false)
  const [mode] = useState<Parameters<typeof mountMusicAnalysis>[1]>(() =>
    route.query.mode === 'multitrack' || route.query.mode === 'humming' ? route.query.mode : 'separate')
  const info = useCatalogResource(getMusicToolInfo)
  const tabGroup = useId()
  const tabRefs = useRef<Array<HTMLButtonElement | null>>([])
  const panelId = (key: string) => `${tabGroup}-${key}-panel`
  const tabId = (key: string) => `${tabGroup}-${key}-tab`

  function selectView(key: typeof view) {
    setView(key)
    if (key === 'instruments') setInstrumentVisited(true)
  }

  function navigateTabs(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    let next: number
    switch (event.key) {
      case 'ArrowLeft': next = (index + views.length - 1) % views.length; break
      case 'ArrowRight': next = (index + 1) % views.length; break
      case 'Home': next = 0; break
      case 'End': next = views.length - 1; break
      default: return
    }
    const target = views[next]
    if (!target) return
    event.preventDefault()
    selectView(target.key)
    tabRefs.current[next]?.focus()
  }

  const status = info.loading ? '正在检查分轨工具…' : info.error ? '工具状态读取失败' : !info.data?.demucs_installed ? '分轨工具未安装' :
    info.data.audio_separator_installed ? '四轨/六轨已安装' : '四轨已安装'

  return <main className="music-tools-page" aria-labelledby="music-tools-title">
    <header className="music-tools-head">
      <div className="music-tools-title-block">
        <h1 id="music-tools-title">音乐工具</h1>
        <div className="music-tools-tabs" role="tablist" aria-label="音乐工具视图">
          {views.map(({ key, label }, index) => <button key={key} type="button" role="tab" id={tabId(key)}
            ref={node => { tabRefs.current[index] = node }} aria-controls={panelId(key)}
            aria-selected={view === key} tabIndex={view === key ? 0 : -1} onClick={() => selectView(key)}
            onKeyDown={event => navigateTabs(event, index)}>{label}</button>)}
        </div>
      </div>
      <div className="music-tools-status">
        <span role="status" className={info.data?.demucs_installed ? 'is-installed' : ''}>{status}</span>
        {info.error && <button type="button" onClick={info.retry}>重试</button>}
      </div>
    </header>
    <AnalysisWorkspace id={panelId('workspace')} label={tabId('workspace')}
      initialMode={mode} active={view === 'workspace'} toolInfo={info.data} />
    <section className="instrument-registry-panel" role="tabpanel" id={panelId('instruments')}
      aria-labelledby={tabId('instruments')} hidden={view !== 'instruments'}>
      {instrumentVisited && <InstrumentRegistry />}
    </section>
  </main>
}

export default function MusicToolsRoute({ account, route }: ReactRouteServices) {
  const generation = useSyncExternalStore(account.subscribe, account.getGeneration)
  return <MusicToolsPage key={generation} route={route} />
}

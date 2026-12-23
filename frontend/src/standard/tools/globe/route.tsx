import React, { lazy, Suspense, useCallback, useEffect, useState, useSyncExternalStore } from 'react'
import { WorldClock } from './WorldClock'
import { CountryInfo } from './CountryInfo'
import { EncyclopediaSummary } from './EncyclopediaSummary'
import { MapDisplayMenu } from './MapDisplayMenu'
import { createAdminRegions } from './adminRegionStore'
import { adminSource, type AdminFeature, type AdminViewport } from './adminRegions'
import { displayStorageKey, parseMapDisplay, type DisplayKey } from './mapDisplay'
import './globe.css'

const GlobeSurface = lazy(() => import('./GlobeSurface'))
const EqualEarthMap = lazy(() => import('./EqualEarthMap'))
const regionLevels = ['国家级', '省级', '地级', '区县级']
type Projection = 'globe' | 'equalEarth'

export default function GlobePage() {
  const [projection, setProjection] = useState<Projection>('globe')
  const [night, setNight] = useState(true)
  const [selectedCountry, setSelectedCountry] = useState('')
  const [selectedRegion, setSelectedRegion] = useState<AdminFeature | null>(null)
  const [display, setDisplay] = useState(() => {
    try { return parseMapDisplay(localStorage.getItem(displayStorageKey)) } catch { return parseMapDisplay(null) }
  })
  const [menu, setMenu] = useState<{ x: number; y: number } | null>(null)
  const [map, setMap] = useState({ ready: false, error: '' })
  const [attempt, setAttempt] = useState(0)
  const [admin] = useState(() => createAdminRegions())
  const regions = useSyncExternalStore(admin.subscribe, admin.getSnapshot)
  const autoRegions = display.autoRegions && selectedCountry === '中国'
  const globe = projection === 'globe'

  useEffect(() => () => admin.dispose(), [admin])
  useEffect(() => {
    if (!autoRegions) admin.update(null, false)
  }, [admin, autoRegions])

  const updateViewport = useCallback((value: AdminViewport) => admin.update(value, autoRegions), [admin, autoRegions])
  const closeMenu = useCallback(() => setMenu(null), [])

  function selectCountry(country: string) {
    if (!country) return
    setSelectedCountry(country)
    setSelectedRegion(null)
  }

  function selectRegion(region: AdminFeature) {
    setSelectedCountry('中国')
    setSelectedRegion(region)
  }

  function selectProjection(value: Projection) {
    if (value === projection) return
    closeMenu()
    admin.setInteracting(false)
    setProjection(value)
  }

  function toggle(key: DisplayKey) {
    const next = { ...display, [key]: !display[key] }
    setDisplay(next)
    try { localStorage.setItem(displayStorageKey, JSON.stringify(next)) } catch { /* Keep the in-page setting. */ }
  }

  const region = selectedRegion?.properties
  return <main className="globe-page" aria-label="地球仪">
    <WorldClock />
    <section aria-labelledby="globe-heading">
      <header className="section-heading">
        <h2 id="globe-heading">地球仪</h2>
        {globe && <button type="button" className={night ? 'night-toggle active' : 'night-toggle'}
          aria-pressed={night} onClick={() => setNight(value => !value)}>昼夜</button>}
      </header>
      <section className="globe-frame" aria-label="交互式世界地图" onContextMenu={event => {
        event.preventDefault(); event.stopPropagation(); setMenu({ x: event.clientX, y: event.clientY })
      }}>
        <Suspense fallback={null}><GlobeSurface attempt={attempt}
          view={{ visible: globe, display, night, country: selectedCountry, region: region?.code ?? '', features: regions.features }}
          events={{
            viewport: value => { if (globe) updateViewport(value) },
            interacting: active => { if (globe) admin.setInteracting(active) },
            selectCountry, selectRegion,
            status: (ready, error) => setMap(previous => previous.ready === ready && previous.error === error ? previous : { ready, error }),
          }} /></Suspense>
        {!globe && <Suspense fallback={<p className="map-status" role="status">正在加载平面地图…</p>}>
          <EqualEarthMap selectedCountry={selectedCountry} selectedRegion={region?.code ?? ''} showLabels={display.countries}
            adminFeatures={regions.features} adminBoundaries={display.adminBoundaries} adminNames={display.adminNames}
            selectCountry={selectCountry} selectRegion={selectRegion} viewport={updateViewport} onInteracting={admin.setInteracting} />
        </Suspense>}
        {menu && <MapDisplayMenu {...menu} flat={!globe} settings={display} toggle={toggle} close={closeMenu} />}
        {globe && <MapAttribution />}
        <div className="map-toolbar"><div className="projection-switch" role="group" aria-label="地图投影">
          <button type="button" className={globe ? 'active' : ''} aria-pressed={globe} onClick={() => selectProjection('globe')}>地球</button>
          <button type="button" className={!globe ? 'active' : ''} aria-pressed={!globe} onClick={() => selectProjection('equalEarth')}>平面</button>
        </div></div>
        {globe && (map.error || !map.ready) && <div className="map-status" role="status">
          <span>{map.error || '正在加载世界地图…'}</span>
          {map.error && <button type="button" onClick={() => setAttempt(value => value + 1)}>重试</button>}
        </div>}
        {(regions.features.length > 0 || regions.error) && <div className="admin-source">
          <a href={adminSource} target="_blank" rel="noopener noreferrer">行政区划 · DataV</a>
          {regions.error && <button type="button" onClick={admin.retry}>{regions.error} · 重试</button>}
        </div>}
      </section>
      {region ? <article className="region-info"><h2>{region.name}</h2>
        <p>中国 · {regionLevels[region.level]} · {region.code}</p>
        <EncyclopediaSummary key={region.code} title={region.name} />
      </article> : selectedCountry && <CountryInfo key={selectedCountry} country={selectedCountry} />}
    </section>
  </main>
}

function MapAttribution() {
  return <details className="map-attribution">
    <summary aria-label="地图数据来源" title="地图数据来源">ⓘ</summary>
    <div><a href="https://openfreemap.org/" target="_blank" rel="noopener noreferrer">OpenFreeMap</a> · © <a href="https://openmaptiles.org/" target="_blank" rel="noopener noreferrer">OpenMapTiles</a> · © <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">OpenStreetMap contributors</a></div>
  </details>
}

import { Map, LngLat, ScaleControl, setWorkerUrl, type GeoJSONSource, type ExpressionSpecification, type FilterSpecification } from 'maplibre-gl'
import mapWorkerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url'
import 'maplibre-gl/dist/maplibre-gl.css'
import { chooseDragAxis, constrainGlobeCamera, preserveGlobeScale, GLOBE_CENTER_LATITUDE, type DragAxis } from './cameraConstraints'
import { fitGlobeZoom } from './fitGlobe'
import { countries, countryAt } from './countryData'
import { showBasemapLabel, displayGroup, type MapDisplay } from './mapDisplay'
import { nightShading } from './dayNight'
import type { AdminFeature, AdminViewport } from './adminRegions'

setWorkerUrl(mapWorkerUrl)

export interface GlobeView {
  visible: boolean
  display: MapDisplay
  night: boolean
  country: string
  region: string
  features: AdminFeature[]
}

export interface GlobeEvents {
  viewport(view: AdminViewport): void
  interacting(active: boolean): void
  selectCountry(country: string): void
  selectRegion(region: AdminFeature): void
  status(ready: boolean, error: string): void
}

/** Owns the MapLibre instance and its listeners for one canvas. React owns selections and overlays. */
export function mountGlobe(container: HTMLDivElement, current: () => GlobeView, events: GlobeEvents) {
  let map: Map | undefined
  let loadingTimer: ReturnType<typeof setTimeout> | undefined
  let ready = false
  let autoFit = true
  let rendered: GlobeView | undefined
  const pointers = new Set<number>()
  let drag: { id: number; x: number; y: number; latitude: number; longitude: number; axis: DragAxis | null } | undefined
  let suppressClick = false
  let dragFrame = 0
  let pendingDrag: { x: number; y: number } | undefined

  function updateAdminView() {
    if (!map || !ready || !current().visible) return
    const instance = map
    events.viewport({ width: container.clientWidth, height: container.clientHeight, unproject(x, y) {
      const point = instance.unproject([x, y])
      const check = instance.project(point)
      return Number.isFinite(point.lng) && Number.isFinite(point.lat) && Math.hypot(check.x - x, check.y - y) < 2 ? [point.lng, point.lat] : null
    } })
  }

  function updateNight() {
    const source = map?.getSource('night-shade')
    if (!source || !current().visible || !current().night) return
    ;(source as GeoJSONSource).setData(nightShading(new Date()))
  }

  function synchronize() {
    if (!map || !map.getSource('admin-regions') || !current().visible) return
    const { display, features, country, region, night } = current()
    if (rendered?.night !== night) {
      map.setLayoutProperty('night-shade', 'visibility', night ? 'visible' : 'none')
      if (night) updateNight()
    }
    if (rendered?.features !== features) {
      ;(map.getSource('admin-regions') as GeoJSONSource).setData({ type: 'FeatureCollection', features })
      const parents = new Set(features.map(feature => feature.properties.parent))
      ;(map.getSource('admin-labels') as GeoJSONSource).setData({ type: 'FeatureCollection', features: features.filter(feature => !parents.has(feature.properties.code)).map(feature => ({
        type: 'Feature', geometry: { type: 'Point', coordinates: feature.properties.label }, properties: feature.properties,
      })) })
    }
    if (rendered?.display !== display || Boolean(rendered.features.length) !== Boolean(features.length)) {
      map.setLayoutProperty('admin-borders', 'visibility', display.adminBoundaries ? 'visible' : 'none')
      map.setLayoutProperty('admin-names', 'visibility', display.adminNames ? 'visible' : 'none')
      for (const layer of map.getStyle().layers) {
        if (layer.id === 'boundary_3') map.setLayoutProperty(layer.id, 'visibility', display.autoRegions ? 'none' : 'visible')
        const key = displayGroup(layer)
        if (key) map.setLayoutProperty(layer.id, 'visibility', showBasemapLabel(key, display, features.length > 0) ? 'visible' : 'none')
      }
    }
    if (rendered?.country !== country || rendered?.region !== region) {
      map.setFilter('country-selection', ['==', ['get', 'group'], region ? '' : country])
      map.setFilter('admin-selection', ['==', ['get', 'code'], region])
    }
    rendered = current()
  }

  function fitInitialGlobe() {
    if (!map || !autoFit || !current().visible) return
    const zoom = fitGlobeZoom(container.clientWidth, container.clientHeight, map.getCenter().lat, map.getVerticalFieldOfView())
    if (zoom !== null) map.jumpTo({ zoom: Math.max(map.getMinZoom(), Math.min(map.getMaxZoom(), zoom)) })
  }

  function resize() {
    if (!current().visible) return
    map?.resize()
    fitInitialGlobe()
    updateAdminView()
  }

  function flushDrag() {
    dragFrame = 0
    const point = pendingDrag
    pendingDrag = undefined
    if (!point || !drag || !map) return
    const dx = point.x - drag.x, dy = point.y - drag.y
    map.panBy(drag.axis === 'horizontal' ? [-dx, 0] : [0, -dy], { duration: 0 })
    drag.x = point.x
    drag.y = point.y
  }

  function startDrag(event: PointerEvent) {
    if (event.button !== 0 || !map || event.target !== map.getCanvas()) return
    map.getCanvas().setPointerCapture(event.pointerId)
    pointers.add(event.pointerId)
    events.interacting(true)
    if (pointers.size !== 1) {
      cancelAnimationFrame(dragFrame)
      dragFrame = 0
      pendingDrag = undefined
      drag = undefined
      suppressClick = true
      return
    }
    suppressClick = false
    const center = map.getCenter()
    drag = { id: event.pointerId, x: event.clientX, y: event.clientY, latitude: center.lat, longitude: center.lng, axis: null }
  }

  function moveDrag(event: PointerEvent) {
    if (!drag || drag.id !== event.pointerId || !map) return
    drag.axis ??= chooseDragAxis(event.clientX - drag.x, event.clientY - drag.y)
    if (!drag.axis) return
    autoFit = false
    suppressClick = true
    pendingDrag = { x: event.clientX, y: event.clientY }
    if (!dragFrame) dragFrame = requestAnimationFrame(flushDrag)
  }

  function endDrag(event: PointerEvent) {
    if (!pointers.delete(event.pointerId)) return
    cancelAnimationFrame(dragFrame)
    flushDrag()
    if (drag?.id === event.pointerId) drag = undefined
    const canvas = map?.getCanvas()
    if (canvas?.hasPointerCapture(event.pointerId)) canvas.releasePointerCapture(event.pointerId)
    if (!pointers.size) { events.interacting(false); updateAdminView() }
  }

  function initialize() {
    clearTimeout(loadingTimer)
    map?.remove()
    ready = false
    rendered = undefined
    events.status(false, '')
    autoFit = true
    try {
      const instance = new Map({
        container: container,
        attributionControl: false,
        style: 'https://tiles.openfreemap.org/styles/liberty',
        center: [105, GLOBE_CENTER_LATITUDE],
        zoom: 1.2,
        minZoom: -1,
        maxZoom: 18,
        // Bound fill-rate on high-DPI screens; camera updates are also limited to one per frame.
        pixelRatio: Math.min(window.devicePixelRatio || 1, 1.5),
        cancelPendingTileRequestsWhileZooming: true,
        bearing: 0,
        roll: 0,
        minPitch: 0,
        maxPitch: 0,
        pitch: 0,
        dragRotate: false,
        dragPan: false,
        pitchWithRotate: false,
        touchPitch: false,
        touchZoomRotate: false,
        doubleClickZoom: false,
        boxZoom: false,
        keyboard: false,
        // 在相机更新前统一约束，覆盖鼠标、触摸、键盘及动画，避免事后纠正产生抖动。
        transformCameraUpdate: ({ center, zoom }) => {
          const constrained = constrainGlobeCamera(drag?.axis === 'horizontal' ? drag.latitude : center.lat, zoom)
          return {
            center: new LngLat(drag?.axis === 'vertical' ? drag.longitude : center.lng, constrained.latitude),
            zoom: drag?.axis ? preserveGlobeScale(zoom, center.lat, constrained.latitude) : constrained.zoom,
            bearing: constrained.bearing,
            roll: constrained.roll,
            pitch: constrained.pitch,
          }
        },
        localIdeographFontFamily: 'Microsoft YaHei, Noto Sans CJK SC, sans-serif',
        locale: {
          'NavigationControl.ZoomIn': '放大',
          'NavigationControl.ZoomOut': '缩小',
          'NavigationControl.ResetBearing': '朝向正北',
        },
      })
      map = instance
      // Only user camera changes end automatic fitting; initialization/resizing must not.
      instance.on('movestart', event => { if (event.originalEvent) { autoFit = false; events.interacting(true) } })
      fitInitialGlobe()
      instance.addControl(new ScaleControl({ unit: 'metric' }), 'bottom-left')
      instance.on('style.load', () => {
        instance.setProjection({ type: 'globe' })
        fitInitialGlobe()
        instance.addSource('country-details', { type: 'geojson', data: countries })
        const empty = { type: 'FeatureCollection' as const, features: [] }
        instance.addSource('admin-regions', { type: 'geojson', data: empty })
        instance.addSource('admin-labels', { type: 'geojson', data: empty })
        instance.addSource('night-shade', { type: 'geojson', data: empty })
        instance.addLayer({
          id: 'night-shade', type: 'fill', source: 'night-shade',
          paint: { 'fill-color': '#0b1d33', 'fill-opacity': 0.42 },
        }, instance.getStyle().layers.find(layer => layer.type === 'symbol')?.id)
        instance.addLayer({ id: 'admin-hit', type: 'fill', source: 'admin-regions', paint: { 'fill-opacity': 0 } })
        instance.addLayer({ id: 'admin-selection', type: 'fill', source: 'admin-regions', filter: ['==', ['get', 'code'], current().region], paint: { 'fill-color': '#489e8b', 'fill-opacity': .22 } })
        instance.addLayer({ id: 'admin-borders', type: 'line', source: 'admin-regions', paint: { 'line-color': '#528391', 'line-width': ['match', ['get','level'], 1, 1.4, 2, 1, .7], 'line-opacity': .85 } })
        instance.addLayer({ id: 'admin-names', type: 'symbol', source: 'admin-labels', layout: { 'text-field': ['get','name'], 'text-size': 12, 'text-font': ['Noto Sans Regular'] }, paint: { 'text-color': '#315768', 'text-halo-color': '#ffffff', 'text-halo-width': 1.5 } })
        instance.addLayer({
          id: 'country-selection', type: 'fill', source: 'country-details',
          filter: ['==', ['get', 'group'], current().region ? '' : current().country],
          paint: { 'fill-color': '#3b9778', 'fill-opacity': 0.25 },
        }, instance.getStyle().layers.find(layer => layer.type === 'symbol')?.id)
        // 本应用采用中国地图标注口径：台湾使用地区层级，不能沿用底图的 country 层级。
        const taiwan: ExpressionSpecification = ['any', ['==', ['get', 'iso_a2'], 'TW'], ['==', ['get', 'name:en'], 'Taiwan'], ['==', ['get', 'name_en'], 'Taiwan']]
        // OpenFreeMap carries translated names; only replace name labels, retaining road numbers.
        for (const layer of instance.getStyle().layers) {
          if (layer.id.startsWith('admin-')) continue
          if (layer.type !== 'symbol' || !JSON.stringify(layer.layout?.['text-field'] ?? '').includes('name')) continue
          instance.setLayoutProperty(layer.id, 'text-field', [
            'case', taiwan, '中国台湾', [
            'coalesce',
            ['get', 'name:zh-Hans'],
            ['get', 'name:zh'],
            ['get', 'name'],
            ['get', 'name:en'],
            ],
          ])
          if (layer.id.startsWith('label_country_')) {
            instance.setFilter(layer.id, ['all', layer.filter!, ['!', taiwan]] as FilterSpecification)
          } else if (layer.id === 'label_state') {
            instance.setFilter(layer.id, ['any', layer.filter!, ['all', ['==', ['get', 'class'], 'country'], taiwan]] as FilterSpecification)
          }
        }
        synchronize()
      })
      instance.on('click', event => {
        if (suppressClick || !current().visible) return
        const hits = instance.queryRenderedFeatures(event.point, { layers: instance.getLayer('admin-hit') ? ['admin-hit'] : [] }).sort((a,b) => Number(b.properties.level)-Number(a.properties.level))
        const region = current().features.find(feature => feature.properties.code === hits[0]?.properties.code)
        if (region) { events.selectRegion(region); return }
        events.selectCountry(countryAt(event.lngLat.lng, event.lngLat.lat))
      })
      instance.on('load', () => {
        synchronize()
        clearTimeout(loadingTimer)
        ready = true
        updateAdminView()
        events.status(true, '')
      })
      instance.on('error', () => {
        events.status(ready, '部分地图资源加载失败，请检查网络后重试。')
      })
      instance.on('idle', () => { if (ready) events.status(true, '') })
      instance.on('moveend', () => { if (!pointers.size) { events.interacting(false); updateAdminView() } })
      loadingTimer = setTimeout(() => {
        if (!ready) events.status(false, '地图加载较慢，请检查网络或重试。')
      }, 20000)
    } catch {
      events.status(false, '地球仪启动失败，请确认浏览器已开启硬件加速后重试。')
    }
  }

  const pointerEvents = [
    ['pointerdown', startDrag], ['pointermove', moveDrag], ['pointerup', endDrag],
    ['pointercancel', endDrag], ['lostpointercapture', endDrag],
  ] as const
  for (const [name, listener] of pointerEvents) container.addEventListener(name, listener)
  const observer = new ResizeObserver(resize)
  observer.observe(container)
  const nightTimer = setInterval(updateNight, 60_000)
  initialize()

  return {
    synchronize, resize, updateAdminView,
    dispose() {
      observer.disconnect()
      clearInterval(nightTimer)
      for (const [name, listener] of pointerEvents) container.removeEventListener(name, listener)
      cancelAnimationFrame(dragFrame)
      clearTimeout(loadingTimer)
      map?.remove()
      map = undefined
    },
  }
}

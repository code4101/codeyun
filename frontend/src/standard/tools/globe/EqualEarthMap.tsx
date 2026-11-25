import React, { useEffect, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react'
import { geoEqualEarth, geoGraticule10, geoPath } from 'd3-geo'
import { select } from 'd3-selection'
import { zoom, zoomIdentity, type ZoomBehavior, type ZoomTransform } from 'd3-zoom'
import { countries, countryGroup } from './countryData'
import type { AdminFeature, AdminViewport } from './adminRegions'
import './equalEarth.css'

type ViewProps = {
  selectedCountry: string; showLabels: boolean; adminFeatures: AdminFeature[]; adminBoundaries: boolean; adminNames: boolean; selectedRegion: string
  selectCountry: (name: string) => void; selectRegion: (feature: AdminFeature) => void; viewport: (value: AdminViewport) => void
  onInteracting: (active: boolean) => void
}

const sphere = { type: 'Sphere' } as const
const arrows: Record<string, [number, number]> = { ArrowLeft: [50, 0], ArrowRight: [-50, 0], ArrowUp: [0, 50], ArrowDown: [0, -50] }
type Box = [number, number, number, number]

function placeLabel(boxes: Box[], x: number, y: number, halfWidth: number) {
  const box: Box = [x - halfWidth, y - 9, x + halfWidth, y + 9]
  if (boxes.some(previous => box[0] < previous[2] && box[2] > previous[0] && box[1] < previous[3] && box[3] > previous[1])) return false
  boxes.push(box)
  return true
}

function activate<T>(event: KeyboardEvent<SVGPathElement>, select: (value: T) => void, value: T) {
  if (event.key !== 'Enter' && event.key !== ' ') return
  event.preventDefault()
  event.stopPropagation()
  select(value)
}

export default function EqualEarthMap(props: ViewProps) {
  const { selectedCountry, showLabels, adminFeatures, adminBoundaries, adminNames, selectedRegion, selectCountry, selectRegion, viewport, onInteracting } = props
  const svg = useRef<SVGSVGElement>(null)
  const geography = useRef<SVGGElement>(null)
  const behavior = useRef<ZoomBehavior<SVGSVGElement, unknown> | null>(null)
  const notify = useRef(onInteracting)
  const [interacting, setInteracting] = useState(false)
  const [{ width, height }, setSize] = useState({ width: 1000, height: 600 })
  const [transform, setTransform] = useState(zoomIdentity)
  const [hovered, setHovered] = useState('')
  const projection = useMemo(() => geoEqualEarth().fitExtent([[24, 76], [Math.max(25, width - 24), Math.max(77, height - 45)]], sphere), [width, height])
  const path = useMemo(() => geoPath(projection), [projection])
  const geometry = useMemo(() => ({ outline: path(sphere) ?? '', grid: path(geoGraticule10()) ?? '',
    countries: countries.features.map((feature, id) => ({ id, name: feature.properties.name, path: path(feature) ?? '',
      position: projection(feature.properties.label), area: path.area(feature) })),
  }), [projection, path])
  const adminShapes = useMemo(() => adminFeatures.map(feature => ({ feature, path: path(feature) ?? '', area: path.area(feature),
    position: projection(feature.properties.label),
  })), [adminFeatures, projection, path])
  const adminLabels = useMemo(() => {
    const parents = new Set(adminFeatures.map(feature => feature.properties.parent))
    const boxes: Box[] = []
    return adminShapes.flatMap(({ feature, area, position }) => {
      if (parents.has(feature.properties.code) || area * transform.k ** 2 < 1400 || !position) return []
      const [x, y] = transform.apply(position)
      if (x < 0 || x > width || y < 0 || y > height || !placeLabel(boxes, x, y, feature.properties.name.length * 6 + 4)) return []
      return [{ code: feature.properties.code, name: feature.properties.name, x, y }]
    })
  }, [adminFeatures, adminShapes, transform, width, height])
  const labels = useMemo(() => {
    const boxes: Box[] = []
    return [...geometry.countries].sort((a, b) => b.area - a.area).flatMap(country => {
      if (!country.position || country.area * transform.k ** 2 < 180) return []
      const [x, y] = transform.apply(country.position)
      const half = country.name.length * 6 + 4
      if (x < half || x > width - half || y < 60 || y > height - 30 || !placeLabel(boxes, x, y, half)) return []
      return [{ id: country.id, name: country.name, x, y }]
    })
  }, [geometry, transform, width, height])

  useLayoutEffect(() => { notify.current = onInteracting }, [onInteracting])
  useEffect(() => {
    viewport({ width, height, unproject(x, y) {
      const position = projection.invert?.(transform.invert([x, y]))
      if (!position?.every(Number.isFinite)) return null
      const check = projection(position)
      if (!check) return null
      const screen = transform.apply(check)
      return Math.hypot(screen[0] - x, screen[1] - y) < 2 ? position : null
    } })
  }, [projection, transform, width, height, viewport])

  useLayoutEffect(() => {
    const node = svg.current
    if (!node) return
    let frame = 0
    let live: ZoomTransform = zoomIdentity
    const target = select<SVGSVGElement, unknown>(node)
    const drag = zoom<SVGSVGElement, unknown>().scaleExtent([1, 128]).touchable(false)
      .filter(event => event.type === 'wheel' || (event.type === 'mousedown' && event.button === 0 && !event.ctrlKey))
      .on('start', () => { setInteracting(true); notify.current(true) })
      .on('end', () => {
        cancelAnimationFrame(frame)
        frame = 0
        geography.current?.setAttribute('transform', live.toString())
        setTransform(live)
        setInteracting(false)
        notify.current(false)
      })
      .on('zoom', event => {
        // During a gesture, update one SVG group. Recompute label placement after it settles.
        live = event.transform
        if (!frame) frame = requestAnimationFrame(() => {
          frame = 0
          geography.current?.setAttribute('transform', live.toString())
        })
      })
    behavior.current = drag
    target.call(drag)
    const observer = new ResizeObserver(([entry]) => {
      const rect = entry?.contentRect
      if (!rect?.width || !rect.height) return
      setSize({ width: rect.width, height: rect.height })
      drag.extent([[0, 0], [rect.width, rect.height]]).translateExtent([[0, 0], [rect.width, rect.height]])
      target.call(drag.transform, zoomIdentity)
    })
    observer.observe(node)
    return () => {
      cancelAnimationFrame(frame)
      observer.disconnect()
      drag.on('start end zoom', null)
      target.on('.zoom', null)
      behavior.current = null
      notify.current(false)
    }
  }, [])

  function keydown(event: KeyboardEvent<SVGSVGElement>) {
    const drag = behavior.current
    if (!drag) return
    const target = select(event.currentTarget)
    const step = arrows[event.key]
    if (step) {
      event.preventDefault()
      target.call(drag.translateBy, step[0] / transform.k, step[1] / transform.k)
    } else if (event.key === 'Home') {
      event.preventDefault()
      target.call(drag.transform, zoomIdentity)
    }
  }

  return <div className="equal-earth">
    <svg ref={svg} tabIndex={0} role="group" aria-label="平面世界地图，点击国家查看介绍，可拖动或使用方向键移动，滚轮缩放，Home 复位" onKeyDown={keydown}>
      <g ref={geography} transform={transform.toString()}>
        <path d={geometry.outline} fill="#dcecf7" stroke="#acc9df" vectorEffect="non-scaling-stroke" />
        <path d={geometry.grid} fill="none" stroke="#c5dce9" strokeWidth={.6} vectorEffect="non-scaling-stroke" pointerEvents="none" />
        {geometry.countries.map(country => {
          const group = countryGroup(country.name)
          const active = !selectedRegion && selectedCountry === group
          const over = !selectedRegion && hovered && countryGroup(hovered) === group
          return <path key={country.id} d={country.path} className={`country${over ? ' hovered' : ''}${active ? ' selected' : ''}`}
            vectorEffect="non-scaling-stroke" role="button" tabIndex={0} aria-label={`查看${country.name}介绍`} aria-pressed={active}
            onMouseEnter={() => { if (!interacting) setHovered(country.name) }} onMouseLeave={() => { if (!interacting) setHovered('') }}
            onClick={() => selectCountry(group)} onKeyDown={event => activate(event, selectCountry, group)}><title>{country.name}</title></path>
        })}
        {adminShapes.map(({ feature, path }) => {
          const { code, name, level } = feature.properties
          const active = code === selectedRegion
          return <path key={code} d={path} className="admin-region" fill={active ? '#8fc7b980' : 'transparent'}
            stroke={adminBoundaries ? '#608d99' : 'none'} strokeWidth={level === 1 ? 1.2 : .7} vectorEffect="non-scaling-stroke"
            role="button" tabIndex={0} aria-label={name} aria-pressed={active}
            onClick={event => { event.stopPropagation(); selectRegion(feature) }} onKeyDown={event => activate(event, selectRegion, feature)}><title>{name}</title></path>
        })}
      </g>
      {adminNames && !interacting && <g className="labels" aria-hidden="true">{adminLabels.map(label =>
        <text key={label.code} x={label.x} y={label.y}>{label.name}</text>)}</g>}
      {showLabels && !interacting && <g className="labels" aria-hidden="true">{labels.map(label =>
        <text key={label.id} x={label.x} y={label.y}>{label.name}</text>)}</g>}
    </svg>
    <div className="map-caption">{hovered || selectedCountry || '点击国家查看介绍'}</div>
    <div className="attribution"><a href="https://www.naturalearthdata.com/" target="_blank" rel="noopener noreferrer">Natural Earth</a> ·
      <a href="https://d3js.org/d3-geo/cylindrical#geoEqualEarth" target="_blank" rel="noopener noreferrer">D3</a></div>
  </div>
}

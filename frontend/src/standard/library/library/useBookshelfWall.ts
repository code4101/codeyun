import { useLayoutEffect, useRef, useState, type CSSProperties, type RefObject } from 'react'
import { alignWallSites, wallSitePosition, type WallSitePosition, type WallSitePositions } from './bookshelfWallLayout'

export interface WallSiteCard {
  id: string
  title: string
  url: string
  tooltip?: string
  icon?: string
  fallback: string
  logoSize: number
  onContext: () => void
  onIconError: () => void
}

export interface BookshelfWallModel {
  scope: string
  positions: WallSitePositions
  legacyPositions: Record<string, { x: number; y: number }>
  onExpanded?: (width: number) => void
  migrate: (positions: WallSitePositions) => void
  commit: (positions: WallSitePositions, defaults?: WallSitePositions) => void
}

type Selection = { row: number; ids: string[]; toolbar?: CSSProperties }
type Marquee = { row: number; style: CSSProperties }
type Preview = { id: string; defaults: WallSitePositions; target?: WallSitePosition }

function measureSites(layer: HTMLElement) {
  return [...layer.querySelectorAll<HTMLElement>('[data-wall-site-id]')].map(element => ({
    id: element.dataset.wallSiteId!, rect: element.getBoundingClientRect(),
  }))
}

export function useBookshelfWall(surface: RefObject<HTMLDivElement | null>, model: BookshelfWallModel | undefined,
  enabled: boolean, nearEdge: (event: PointerEvent) => void) {
  const [preview, setPreview] = useState<Preview | null>(null)
  const [selection, setSelection] = useState<Selection | null>(null)
  const [marquee, setMarquee] = useState<Marquee | null>(null)
  const gesture = useRef<(() => void) | null>(null)
  const suppressed = useRef<string | null>(null)
  const clickReset = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)

  useLayoutEffect(() => {
    if (!enabled || !model?.onExpanded) return
    const width = surface.current?.querySelector<HTMLElement>('[data-wall-shelf-index="0"]')?.offsetWidth
    if (width) model.onExpanded(width)
  }, [enabled, model, surface])

  useLayoutEffect(() => {
    setPreview(null)
    setSelection(null)
    setMarquee(null)
    return () => {
      gesture.current?.()
      clearTimeout(clickReset.current)
      suppressed.current = null
    }
  }, [model?.scope, enabled])

  useLayoutEffect(() => {
    if (!enabled || !model || !Object.keys(model.legacyPositions).length) return
    const layer = surface.current?.querySelector<HTMLElement>('[data-wall-shelf-index="0"]')
    if (!layer) return
    const bounds = layer.getBoundingClientRect()
    if (!bounds.width || !bounds.height) return
    const positions: WallSitePositions = {}
    for (const { id, rect } of measureSites(layer)) {
      const point = model.legacyPositions[id]
      if (!point) continue
      positions[id] = wallSitePosition(0, bounds, bounds.left + point.x + rect.width / 2,
        bounds.top + point.y + rect.height / 2, rect.width, rect.height)
    }
    if (Object.keys(positions).length) model.migrate(positions)
  }, [enabled, model, surface])

  function track(event: PointerEvent, move: (event: PointerEvent) => void, finish: (commit: boolean) => void,
    hold?: () => void) {
    if (!enabled || event.button !== 0 || !event.isPrimary || gesture.current) return
    const { pointerId } = event
    const controller = new AbortController()
    const { signal } = controller
    const timer = hold && setTimeout(hold, 350)
    function stop() {
      controller.abort()
      clearTimeout(timer)
      gesture.current = null
    }
    function end(commit: boolean) {
      stop()
      finish(commit)
    }
    gesture.current = stop
    window.addEventListener('pointermove', e => {
      if (e.pointerId === pointerId) move(e)
    }, { signal, passive: false })
    window.addEventListener('pointerup', e => {
      if (e.pointerId === pointerId && e.button === 0) end(true)
    }, { signal })
    window.addEventListener('pointercancel', e => {
      if (e.pointerId === pointerId) end(false)
    }, { signal })
    window.addEventListener('blur', () => end(false), { signal })
    window.addEventListener('keydown', e => {
      if (e.key === 'Escape') end(false)
    }, { signal })
    return true
  }

  function startSite(event: PointerEvent, element: HTMLAnchorElement, id: string) {
    const root = surface.current
    if (!root || !model) return
    const { clientX, clientY } = event
    let defaults: WallSitePositions | undefined
    let target: WallSitePosition | undefined
    const activate = () => {
      if (defaults || !root.contains(element)) return
      defaults = {}
      for (const layer of root.querySelectorAll<HTMLElement>('[data-wall-shelf-index]')) {
        const row = Number(layer.dataset.wallShelfIndex)
        const bounds = layer.getBoundingClientRect()
        for (const { id, rect } of measureSites(layer)) {
          if (!model.positions[id]) {
            defaults[id] = wallSitePosition(row, bounds, rect.x + rect.width / 2, rect.y + rect.height / 2, rect.width, rect.height)
          }
        }
      }
      setSelection(null)
      setPreview({ id, defaults })
    }
    track(event, move => {
      if (!defaults && Math.hypot(move.clientX - clientX, move.clientY - clientY) <= 8) return
      activate()
      if (!defaults) return
      move.preventDefault()
      nearEdge(move)
      const row = root.ownerDocument.elementFromPoint(move.clientX, move.clientY)?.closest<HTMLElement>('.bookshelf-row')
      if (!row || !root.contains(row)) return
      const layer = row.querySelector<HTMLElement>('[data-wall-shelf-index]')
      const card = root.querySelector<HTMLElement>('[data-wall-site-id="' + CSS.escape(id) + '"]')
      if (!layer || !card) return
      target = wallSitePosition(Number(row.dataset.shelfIndex), layer.getBoundingClientRect(),
        move.clientX, move.clientY, card.offsetWidth, card.offsetHeight)
      setPreview({ id, defaults, target })
    }, commit => {
      setPreview(null)
      if (!defaults || !commit) return
      suppressed.current = id
      clearTimeout(clickReset.current)
      clickReset.current = setTimeout(() => { suppressed.current = null }, 0)
      if (target) model.commit({ [id]: target }, defaults)
    }, activate)
  }

  function startSelection(event: PointerEvent, row: number, container: HTMLElement) {
    const layer = container.querySelector<HTMLElement>('[data-wall-shelf-index]')
    const target = event.target
    if (!layer || !(target instanceof Element)
      || target.closest('.book-group, .bookshelf-wall-site, .wall-site-selection-toolbar')
      || !layer.querySelector('[data-wall-site-id]')) return
    function point(event: PointerEvent, rect: DOMRect) {
      return {
        x: Math.min(rect.width, Math.max(0, event.clientX - rect.left)),
        y: Math.min(rect.height, Math.max(0, event.clientY - rect.top)),
      }
    }
    const start = point(event, layer.getBoundingClientRect())
    let active = false
    const started = track(event, move => {
      const rect = layer.getBoundingClientRect()
      const current = point(move, rect)
      active ||= Math.hypot(current.x - start.x, current.y - start.y) > 4
      if (!active) return
      move.preventDefault()
      const left = Math.min(start.x, current.x)
      const top = Math.min(start.y, current.y)
      const width = Math.abs(current.x - start.x)
      const height = Math.abs(current.y - start.y)
      setMarquee({ row, style: { left, top, width, height } })
      const selected = measureSites(layer).filter(({ rect: card }) =>
        card.right >= rect.left + left && card.left <= rect.left + left + width
        && card.bottom >= rect.top + top && card.top <= rect.top + top + height)
      const centers = selected.map(({ rect: card }) => wallSitePosition(row, rect,
        card.x + card.width / 2, card.y + card.height / 2, card.width, card.height))
      const toolbar = centers.length >= 2 ? {
        left: (centers.reduce((sum, center) => sum + center.xRatio, 0) * 100 / centers.length) + '%',
        top: Math.min(88, Math.max(...centers.map(center => center.yRatio)) * 100 + 24) + '%',
      } : undefined
      setSelection({ row, ids: selected.map(site => site.id), toolbar })
    }, commit => {
      setMarquee(null)
      if (!commit) setSelection(null)
    })
    if (started) {
      event.preventDefault()
      setSelection(null)
    }
  }

  function align() {
    if (!enabled || !selection || !model) return
    const layer = surface.current?.querySelector<HTMLElement>('[data-wall-shelf-index="' + selection.row + '"]')
    if (!layer) return
    const sites = measureSites(layer).filter(site => selection.ids.includes(site.id))
    if (sites.length >= 2) model.commit(alignWallSites(selection.row, layer.getBoundingClientRect(), sites))
  }

  useLayoutEffect(() => {
    function escape(event: KeyboardEvent) {
      if (event.key === 'Escape') setSelection(null)
    }
    if (!enabled) return
    window.addEventListener('keydown', escape)
    return () => window.removeEventListener('keydown', escape)
  }, [enabled])

  const positions = preview ? {
    ...preview.defaults, ...model?.positions, ...(preview.target && { [preview.id]: preview.target }),
  } : model?.positions
  return {
    preview, positions, selection, marquee, startSite, startSelection,
    align, suppressed, clearSelection: () => setSelection(null),
  }
}

import React, { useLayoutEffect, useRef } from 'react'
import { registerContextMenuSurface } from '@/utils/contextMenu'
import './screenshotAnnotationViewport.css'

type CanvasSize = { width: string; height: string; aspectRatio: string }
type BoxStyle = { left: string; top: string; width: string; height: string }
export type ShapeCorner = 'top-left' | 'bottom-right'

export interface ScreenshotAnnotationSurface {
  target: HTMLDivElement
  imageId: string
  title: string
  source: string
  missing: boolean
  placeholder: string
  size: CanvasSize
  content: CanvasSize & { transform: string; transformOrigin: string }
  panReady: boolean
  panning: boolean
  occlusion: { id: string; box: BoxStyle }[]
  shapes: { id: string; box: BoxStyle; active: boolean; locked: boolean; sceneIdentity: boolean }[]
  draft: BoxStyle | null
  menu: { x: number; y: number; canCopy: boolean; canPaste: boolean } | null
  bind(viewport: HTMLDivElement | null, wrap: HTMLDivElement | null): void
  wheel(event: WheelEvent): void
  mouseDown(event: MouseEvent): void
  startDraft(event: PointerEvent): void
  startMove(event: PointerEvent, id: string, handle: HTMLElement): void
  startResize(event: PointerEvent, id: string, corner: ShapeCorner, handle: HTMLElement): void
  contextMenu(event: MouseEvent, id: string): void
  recoverImage(imageId: string, source: string): void
  retryImage(): void
  copy(): void
  paste(): void
  remove(): void
}

const corners = [['top-left', '拖拽调整左上角'], ['bottom-right', '拖拽调整右下角']] as const

export default function ScreenshotAnnotationViewport({ surface }: { surface: ScreenshotAnnotationSurface }) {
  const viewportRef = useRef<HTMLDivElement>(null)
  const wrapRef = useRef<HTMLDivElement>(null)
  const { size, content, bind, wheel, mouseDown, panReady, panning, menu } = surface

  useLayoutEffect(() => {
    const viewport = viewportRef.current
    const wrap = wrapRef.current
    if (!viewport || !wrap) return
    bind(viewport, wrap)
    const removeContextSurface = registerContextMenuSurface(wrap, { selector: '.annotation-shape:not(.is-draft)' })
    viewport.addEventListener('wheel', wheel, { passive: false })
    viewport.addEventListener('mousedown', mouseDown, true)
    return () => {
      viewport.removeEventListener('wheel', wheel)
      viewport.removeEventListener('mousedown', mouseDown, true)
      removeContextSurface()
      bind(null, null)
    }
  }, [bind, wheel, mouseDown])

  return <>
    <div ref={viewportRef} style={size}
      className={`screenshot-preview annotation-preview${panning ? ' is-panning' : panReady ? ' is-pan-ready' : ''}`}>
      <div className="screenshot-workspace" style={size}>
        <div ref={wrapRef} className="screenshot-image-wrap annotation-image-wrap" style={content}
          onPointerDown={event => surface.startDraft(event.nativeEvent)}>
          {surface.source
            ? <img className="screenshot-image annotation-image" src={surface.source} alt={surface.title} style={size}
              draggable={false} onError={() => surface.recoverImage(surface.imageId, surface.source)} />
            : <div className={`empty-image-surface${surface.missing ? ' is-missing' : ''}`}
              onPointerDown={event => event.stopPropagation()} onClick={event => {
              event.stopPropagation()
              surface.retryImage()
            }}><span>{surface.placeholder}</span></div>}
          {surface.occlusion.map(({ id, box }) => <div key={`occlusion-${id}`} className="annotation-occlusion-mask" style={box} />)}
          {surface.shapes.map(shape => <div key={shape.id} data-shape-id={shape.id} style={shape.box}
            className={['annotation-shape', shape.active && 'is-active', shape.locked && 'is-locked',
              shape.sceneIdentity && 'is-scene-identity'].filter(Boolean).join(' ')}
            onPointerDown={event => {
              event.stopPropagation()
              surface.startMove(event.nativeEvent, shape.id, event.currentTarget)
            }}
            onContextMenu={event => {
              event.preventDefault()
              event.stopPropagation()
              surface.contextMenu(event.nativeEvent, shape.id)
            }}>
            {!shape.locked && corners.map(([corner, label]) => <button key={corner} type="button"
              className={`shape-corner-handle is-${corner}`} title={label} aria-label={label} onPointerDown={event => {
                event.stopPropagation()
                surface.startResize(event.nativeEvent, shape.id, corner, event.currentTarget)
              }} />)}
          </div>)}
          {surface.draft && <div className="annotation-shape is-draft" style={surface.draft} />}
        </div>
      </div>
    </div>
    {menu && <div className="asset-context-menu shape-context-menu" style={{ left: menu.x, top: menu.y }}
      onClick={event => event.stopPropagation()} onContextMenu={event => event.preventDefault()}>
      <button type="button" disabled={!menu.canCopy} onClick={surface.copy}>复制</button>
      <button type="button" disabled={!menu.canPaste} onClick={surface.paste}>粘贴</button>
      <button type="button" className="is-danger" disabled={!menu.canCopy} onClick={surface.remove}>删除</button>
    </div>}
  </>
}

import type { EditorView } from '@milkdown/kit/prose/view'

/** 右下角拖拽沿图片对角线投影，锁定宽高比并限制在正文宽度内。 */
export function resizedImage(width: number, height: number, dx: number, dy: number, maxWidth: number) {
  const scale = 1 + (dx * width + dy * height) / (width * width + height * height)
  const lower = Math.min(1, 48 / width)
  const upper = Math.max(lower, maxWidth / width)
  const bounded = Math.max(lower, Math.min(upper, scale))
  return { width: width * bounded, height: height * bounded }
}

/** 复用 Crepe 的图片比例字段和 Markdown 序列化；只替换它默认仅按纵坐标缩放的交互。 */
export function startImageResize(event: PointerEvent, view: EditorView, changed: () => void): (() => void) | undefined {
  if (event.button !== 0 || !view.editable || !(event.target instanceof Element)) return
  const handle = event.target.closest<HTMLElement>('.image-resize-handle')
  const block = handle?.closest<HTMLElement>('.milkdown-image-block')
  const image = block?.querySelector<HTMLImageElement>('img')
  if (!handle || !block || !image || !view.dom.contains(block)) return
  const rect = image.getBoundingClientRect()
  const origin = Number(image.dataset.origin)
  if (!rect.width || !rect.height || !origin) return
  event.preventDefault()
  event.stopPropagation()
  const initialHeight = image.style.height
  const maxWidth = Math.max(rect.width, block.clientWidth)
  let height = rect.height
  let active = true
  const move = (e: PointerEvent) => {
    if (e.pointerId !== event.pointerId) return
    e.preventDefault()
    height = resizedImage(rect.width, rect.height, e.clientX - event.clientX, e.clientY - event.clientY, maxWidth).height
    image.style.height = `${height}px`
  }
  const cleanup = () => {
    active = false
    window.removeEventListener('pointermove', move)
    window.removeEventListener('pointerup', up)
    window.removeEventListener('pointercancel', cancel)
    window.removeEventListener('keydown', keydown)
  }
  const cancel = () => { if (!active) return; cleanup(); image.style.height = initialHeight }
  const keydown = (e: KeyboardEvent) => { if (e.key === 'Escape') { e.preventDefault(); cancel() } }
  const up = (e: PointerEvent) => {
    if (e.pointerId !== event.pointerId) return
    move(e)
    cleanup()
    // 用当前 DOM 定位，上传等异步插入引起的位置偏移不会改到其他节点。
    let position: number | undefined
    view.state.doc.descendants((node, pos) => {
      if (node.type.name === 'image-block' && view.nodeDOM(pos) === block) position = pos
    })
    if (position === undefined) return
    image.dataset.height = height.toFixed(2)
    view.dispatch(view.state.tr.setNodeAttribute(position, 'ratio', Number((height / origin).toFixed(2))))
    changed()
  }
  window.addEventListener('pointermove', move, { passive: false })
  window.addEventListener('pointerup', up)
  window.addEventListener('pointercancel', cancel)
  window.addEventListener('keydown', keydown)
  return cancel
}

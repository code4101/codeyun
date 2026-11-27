export interface ComparePoint { x: number; y: number }
export interface CompareRect extends ComparePoint { w: number; h: number }
export interface CompareView { scale: number; offsetX: number; offsetY: number }

export function imageSize(image?: HTMLImageElement) {
  return { width: image?.naturalWidth || 900, height: image?.naturalHeight || 1600 }
}

export function canvasPoint(canvas: HTMLCanvasElement, event: Pick<MouseEvent, 'clientX' | 'clientY'>): ComparePoint {
  const rect = canvas.getBoundingClientRect()
  return {
    x: (event.clientX - rect.left) * canvas.width / (rect.width || 1),
    y: (event.clientY - rect.top) * canvas.height / (rect.height || 1),
  }
}

export function normalizedPoint(point: ComparePoint, image: HTMLImageElement, view: CompareView): ComparePoint {
  const { width, height } = imageSize(image)
  return {
    x: Math.max(0, Math.min(1, (point.x - view.offsetX) / (view.scale * width))),
    y: Math.max(0, Math.min(1, (point.y - view.offsetY) / (view.scale * height))),
  }
}

export function paintCompareCanvas(canvas: HTMLCanvasElement, image: HTMLImageElement | undefined,
  view: CompareView, crosshair: ComparePoint | null, rectangles: readonly CompareRect[], active?: CompareRect,
) {
  const ctx = canvas.getContext('2d')
  if (!ctx) return
  ctx.clearRect(0, 0, canvas.width, canvas.height)
  ctx.fillStyle = '#0f172a'
  ctx.fillRect(0, 0, canvas.width, canvas.height)
  if (!image) return
  const { width, height } = imageSize(image)
  const { scale, offsetX, offsetY } = view
  const w = width * scale
  const h = height * scale
  ctx.imageSmoothingEnabled = false
  ctx.drawImage(image, offsetX, offsetY, w, h)
  ctx.lineWidth = 2
  for (const rect of rectangles) {
    ctx.strokeStyle = rect === active ? '#f59e0b' : '#38bdf8'
    ctx.strokeRect(offsetX + Math.min(rect.x, rect.x + rect.w) * w,
      offsetY + Math.min(rect.y, rect.y + rect.h) * h, Math.abs(rect.w) * w, Math.abs(rect.h) * h)
  }
  if (crosshair) {
    const x = offsetX + crosshair.x * w
    const y = offsetY + crosshair.y * h
    ctx.strokeStyle = 'rgba(239, 68, 68, 0.92)'
    ctx.lineWidth = 1
    ctx.beginPath()
    ctx.moveTo(x, 0)
    ctx.lineTo(x, canvas.height)
    ctx.moveTo(0, y)
    ctx.lineTo(canvas.width, y)
    ctx.stroke()
  }
}

import { createAsyncFrameSampler } from '@/utils/asyncFrameSampler'
import { createLatestRequest } from '@/utils/latestRequest'
import { imageDataToDataUrl } from './annotationImageData'

export interface ShapeToleranceRange {
  width: number
  height: number
  minDataUrl: string
  maxDataUrl: string
}

export interface ShapeToleranceRequest {
  readReference(): Promise<ImageData | null>
  readFrame(width: number, height: number): Promise<ImageData | null>
  save(range: ShapeToleranceRange): boolean
}

export interface ShapeToleranceSnapshot {
  frames: number
  running: boolean
  range: ShapeToleranceRange | null
  error: string
}

export const initialToleranceSnapshot: ShapeToleranceSnapshot = { frames: 0, running: false, range: null, error: '' }

function extremaImage(reference: ImageData) {
  const image = new ImageData(new Uint8ClampedArray(reference.data), reference.width, reference.height)
  for (let index = 3; index < image.data.length; index += 4) image.data[index] = 255
  return image
}

export function createShapeToleranceSession(request: ShapeToleranceRequest, report: (state: ShapeToleranceSnapshot) => void) {
  const requests = createLatestRequest()
  let state = initialToleranceSnapshot
  let stats: { min: ImageData; max: ImageData } | null = null

  function update(patch: Partial<ShapeToleranceSnapshot>) {
    state = { ...state, ...patch }
    report(state)
  }

  function preview() {
    if (!stats) return null
    return {
      width: stats.min.width,
      height: stats.min.height,
      minDataUrl: imageDataToDataUrl(stats.min),
      maxDataUrl: imageDataToDataUrl(stats.max),
    }
  }

  function failure(error: unknown) {
    update({ running: false, error: error instanceof Error ? error.message : '请求失败' })
  }

  const sampler = createAsyncFrameSampler({
    active: () => state.running && stats !== null,
    read: () => stats ? request.readFrame(stats.min.width, stats.min.height) : Promise.resolve(null),
    accept: frame => {
      if (!stats || !frame || frame.width !== stats.min.width || frame.height !== stats.min.height) return
      for (let offset = 0; offset < frame.data.length; offset += 4) {
        for (let channel = offset; channel < offset + 3; channel++) {
          stats.min.data[channel] = Math.min(stats.min.data[channel], frame.data[channel])
          stats.max.data[channel] = Math.max(stats.max.data[channel], frame.data[channel])
        }
      }
      const frames = state.frames + 1
      update({ frames, range: frames % 5 === 1 ? preview() : state.range })
    },
    onError: failure,
  })

  function stop() {
    requests.invalidate()
    sampler.stop()
  }

  async function reset() {
    stop()
    const current = requests.begin()
    stats = null
    update(initialToleranceSnapshot)
    try {
      const reference = await request.readReference()
      if (!current() || !reference) return false
      stats = { min: extremaImage(reference), max: extremaImage(reference) }
      update({ range: preview() })
      return true
    } catch (error) {
      if (current()) failure(error)
      return false
    }
  }

  return {
    reset,
    async start() {
      if (state.running || (!stats && !(await reset())) || !stats) return
      update({ running: true, error: '' })
      sampler.start()
    },
    pause() {
      stop()
      update({ running: false, range: preview() })
    },
    dispose() {
      stop()
      stats = null
    },
    save() {
      const range = preview()
      return !!range?.minDataUrl && !!range.maxDataUrl && request.save(range)
    },
  }
}

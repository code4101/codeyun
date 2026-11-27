import type { FanxiuGameWindow2MatchDebug } from '@/api/fanxiu/gameWindow'

export type ShapeRecognitionPanel = {
  kind: 'debug'
  result: FanxiuGameWindow2MatchDebug
  close(): void
} | {
  kind: 'discriminator'
  title: string
  sync: boolean
  imageId: number | null
  shapeId: string
  candidates: { id: string; label: string }[]
  members: { imageId: number; shapeId: string; label: string }[]
  ready: boolean
  running: boolean
  text: string
  previews: readonly [string, string, string]
  close(): void
  save(): void
  add(): void
  refresh(): void
  start(): void
  pause(): void
  remove(id: string): void
  setTitle(value: string): void
  setSync(value: boolean): void
  setImage(value: number | null): void
  setShape(value: string): void
  setLabel(id: string, value: string): void
}

import type { SoulLayout } from './soulLayout'
import { solveSoulLayout } from './solveSoulLayout'

self.onmessage = (event: MessageEvent<SoulLayout>) => {
  try {
    self.postMessage({ solution: solveSoulLayout(event.data) })
  } catch {
    self.postMessage({ error: '计算出错' })
  }
}

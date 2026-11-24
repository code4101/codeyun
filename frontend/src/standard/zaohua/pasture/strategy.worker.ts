import { calculateStrategy, PlantingSearchLimit, type StrategyInput } from './pastureStrategy'

self.onmessage = (event: MessageEvent<StrategyInput>) => {
  try {
    self.postMessage({ plan: calculateStrategy(event.data), error: '' })
  } catch (error) {
    const message = error instanceof PlantingSearchLimit ? '种植组合过多，请减少策略行或格子数。' : '种植分配计算失败。'
    self.postMessage({ plan: null, error: message })
  }
}

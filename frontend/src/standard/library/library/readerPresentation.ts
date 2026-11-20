import { inject, type InjectionKey, type Ref, type ComputedRef } from 'vue'

export interface ReaderPresentation {
  active: Ref<boolean>
  layout: Ref<'single' | 'double'>
  columns: ComputedRef<number>
  turn: Ref<((direction: number) => void) | null>
  status: Ref<string>
  enter: () => Promise<void>
  exit: () => Promise<void>
}
// 异步阅读器与工作区可能在热更新/发布切换时加载不同模块副本。
// 标识必须跨副本一致，否则菜单能切双页，阅读器却收不到布局和翻页状态。
export const readerPresentationKey: InjectionKey<ReaderPresentation> = Symbol.for('codeyun.reader.presentation')
export const useReaderPresentation = () => inject(readerPresentationKey, null)

/** 页序号从零开始。对齐跨页起点，保证切换模式和最后一组不会漏页。 */
export function spreadStart(index: number, columns: number) {
  return Math.floor(Math.max(0, index) / columns) * columns
}

export function turnSpread(page: number, total: number, direction: number, columns: number) {
  const start = spreadStart(page - 1, columns)
  return Math.max(1, Math.min(spreadStart(total - 1, columns) + 1, start + Math.sign(direction) * columns + 1))
}

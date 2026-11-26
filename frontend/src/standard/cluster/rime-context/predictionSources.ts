import type { RimeContextPredictionSource } from '@/api/rimeContextPrediction'

export const indexSourceOptions: { value: RimeContextPredictionSource; label: string; title: string }[] = [
  { value: 'snapshot', label: '完整索引', title: '用于分析，包含前文片段、当前拼音和候选分布。' },
  { value: 'hot', label: '全局热索引', title: '小狼毫输入时加载的全局快速候选表。' },
  { value: 'context_hot', label: '前文热索引', title: '小狼毫输入时加载的前文加权候选表。' },
  { value: 'seed', label: '手动规则', title: '人工固定的纠偏和置顶规则。' },
]

export const isGlobalContext = (value: string) => value === '__global'
export const displayContext = (value: string) => isGlobalContext(value) ? '[起始]' : value

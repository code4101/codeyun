import type { RimePerformanceResponse, RimeRuntimeConfigResponse, RimeRuntimeConfigField } from '@/api/rimeContextPrediction'

export function configGroups(config: RimeRuntimeConfigResponse) {
  return runtimeConfigGroups.map(group => ({
    title: group.title,
    keys: group.keys.filter(key => Boolean(config.fields[key])),
  })).filter(group => group.keys.length)
}

export function runtimeOptions(key: string, field: RimeRuntimeConfigField) {
  const values = [...(field.values ?? [])]
  if (key === 'commit_capture_mode') values.sort((a, b) => (runtimeModeInfo[b]?.rank ?? 0) - (runtimeModeInfo[a]?.rank ?? 0))
  return values.map(value => {
    const mode = key === 'commit_capture_mode' ? runtimeModeInfo[value] : undefined
    return { value, label: mode ? `${mode.rank} ${mode.label}` : value, detail: mode?.detail }
  })
}

export function configHint(key: string, value: unknown) {
  if (key !== 'commit_capture_mode') return runtimeConfigHints[key] || key
  const mode = runtimeModeInfo[String(value ?? '')]
  return mode ? `强度 ${mode.rank}/7：${mode.detail}` : '从 7 到 1 逐级减轻捕捉链路。'
}

export function performanceOverview(state: RimePerformanceResponse | null) {
  const sections = Object.entries(state?.sections ?? {}).map(([key, values]) => ({ key, ...values }))
    .sort((a, b) => (b.total_ms || 0) - (a.total_ms || 0) || a.key.localeCompare(b.key))
  return {
    groups: performancePhaseOrder.map(key => {
      const results = sections.filter(section => (performanceSectionPhase[section.key] || 'other') === key)
      return { key, ...performancePhaseLabels[key], sections: results, maxTotalMs: Math.max(0, ...results.map(section => section.total_ms || 0)) }
    }).filter(group => group.sections.length),
    sectionCount: sections.length,
    initTotalMs: state?.sections.init_load_index_total?.total_ms || state?.sections.load_index_total?.total_ms || 0,
    inputTotalMs: state?.sections.translator_total?.total_ms || 0,
    inputCount: state?.sections.translator_total?.count || 0,
    saveTotalMs: state?.sections.commit_hook_total?.total_ms || 0,
  }
}

const runtimeConfigGroups: { title: string; keys: string[] }[] = [
  {
    title: '候选生成',
    keys: [
      'enable_candidate_prediction',
      'max_candidates',
      'max_source_candidates',
      'min_input_length',
      'max_context',
      'prefix_completion_min_length',
      'prefix_completion_weight_ratio',
      'initials_completion_min_length',
      'initials_completion_weight_ratio',
    ],
  },
  {
    title: '语料捕捉',
    keys: [
      'enable_commit_capture',
      'commit_capture_mode',
      'flush_batch_size',
      'flush_interval_seconds',
      'max_buffer_rows',
    ],
  },
  {
    title: '实时功能',
    keys: [
      'enable_context_keys',
      'enable_realtime_learning',
      'capture_to_disk',
    ],
  },
  {
    title: '性能调试',
    keys: [
      'enable_perf_debug',
      'perf_flush_interval_seconds',
    ],
  },
];

const runtimeConfigHints: Record<string, string> = {
  enable_candidate_prediction: '是否启用小狼毫侧智能候选。关闭后不加载预测索引，也不会插入带 * 的候选。',
  max_candidates: '每次插入到候选栏里的智能推荐数量。',
  max_source_candidates: '参与融合排序的来源候选数量。',
  min_input_length: '拼音长度达到这个值后才启用预测。',
  max_context: '最多使用多少个已输入词作为前文。',
  prefix_completion_min_length: '拼音前缀补全的起效长度。',
  prefix_completion_weight_ratio: '拼音补全候选相对完整拼音的折扣。',
  initials_completion_min_length: '首字母缩写补全的起效长度。',
  initials_completion_weight_ratio: '首字母补全候选相对完整拼音的折扣。',
  enable_commit_capture: '是否捕捉已提交文本，用于后续周期性提炼语料。',
  commit_capture_mode: '只控制提交捕捉/保存链路的轻重，不控制候选生成。',
  flush_batch_size: '内存缓冲达到多少条后才允许落盘。',
  flush_interval_seconds: '距离上次落盘多久后才允许落盘。',
  max_buffer_rows: '内存里最多保留多少条待写入输入事件。',
  enable_context_keys: '是否刷新运行时上下文键。',
  enable_realtime_learning: '是否启用小狼毫侧实时学习。',
  capture_to_disk: '是否在输入期间直接写入历史文件。',
  enable_perf_debug: '开启后小狼毫会累计各环节耗时，并按间隔写入调试快照。',
  perf_flush_interval_seconds: '性能调试快照最短写入间隔。',
};

const performanceSectionLabels: Record<string, string> = {
  translator_total: '候选生成总耗时',
  translator_load_index: '输入兜底加载索引',
  init_load_index_total: '初始化加载索引',
  input_fallback_load_index: '输入兜底加载索引',
  translator_split_syllables: '拆分拼音',
  translator_yield_candidates: '输出候选',
  translator_skip_segment: '跳过非完整段',
  load_index_total: '加载索引总耗时',
  load_index_skip: '跳过索引加载',
  build_completion_index: '构建补全索引',
  ingest_hot_index: '加载全局词频',
  ingest_runtime_index: '加载运行词频',
  ingest_seed_index: '加载种子词库',
  ingest_context_hot_index: '加载上下文词频',
  ingest_runtime_context_index: '加载运行上下文',
  sort_index_lists: '排序索引列表',
  score_candidates_total: '候选评分总耗时',
  score_context_lookup: '查询上下文权重',
  score_global_lookup: '查询全局权重',
  score_sort: '候选排序',
  commit_hook_total: '提交捕捉总耗时',
  commit_get_text: '读取提交文本',
  commit_normalize: '规范化提交文本',
  commit_memory_buffer: '写入内存缓冲',
  note_history_token: '记录最近输入',
  append_history_buffer: '写入历史缓冲',
  append_history_disk: '写入历史文件',
  append_events_buffer: '写入事件缓冲',
  append_events_disk: '写入事件文件',
  maybe_flush_buffers: '检查缓冲落盘',
  flush_pending_rows: '写入待处理事件',
  flush_history_rows: '写入历史正文',
  flush_buffers: '缓冲落盘总耗时',
};

type PerformancePhaseKey = 'init' | 'input' | 'save' | 'other';

const performancePhaseOrder: PerformancePhaseKey[] = ['init', 'input', 'save', 'other'];
const performancePhaseLabels: Record<PerformancePhaseKey, { title: string; detail: string }> = {
  init: {
    title: '初始化阶段',
    detail: '加载或构建运行索引，尽量在输入前完成。',
  },
  input: {
    title: '输入阶段',
    detail: '拼音到候选的实时路径，最影响输入手感。',
  },
  save: {
    title: '保存阶段',
    detail: '提交捕捉、内存缓冲和落盘，原则上不应阻塞输入。',
  },
  other: {
    title: '其他环节',
    detail: '暂未归类的调试项。',
  },
};
const performanceSectionPhase: Record<string, PerformancePhaseKey> = {
  init_load_index_total: 'init',
  load_index_total: 'init',
  load_index_skip: 'init',
  build_completion_index: 'init',
  ingest_hot_index: 'init',
  ingest_runtime_index: 'init',
  ingest_seed_index: 'init',
  ingest_context_hot_index: 'init',
  ingest_runtime_context_index: 'init',
  sort_index_lists: 'init',
  translator_load_index: 'input',
  input_fallback_load_index: 'input',
  translator_total: 'input',
  translator_split_syllables: 'input',
  translator_yield_candidates: 'input',
  translator_skip_segment: 'input',
  score_candidates_total: 'input',
  score_context_lookup: 'input',
  score_global_lookup: 'input',
  score_sort: 'input',
  commit_hook_total: 'save',
  commit_get_text: 'save',
  commit_normalize: 'save',
  commit_memory_buffer: 'save',
  note_history_token: 'save',
  append_history_buffer: 'save',
  append_history_disk: 'save',
  append_events_buffer: 'save',
  append_events_disk: 'save',
  maybe_flush_buffers: 'save',
  flush_pending_rows: 'save',
  flush_history_rows: 'save',
  flush_buffers: 'save',
};

const runtimeModeInfo: Record<string, { rank: number; label: string; detail: string }> = {
  deferred_flush: {
    rank: 7,
    label: '完整 · 延迟批量',
    detail: '读取提交文本、规范化、进入内存缓冲，并按批量或间隔落盘。',
  },
  flush_check: {
    rank: 6,
    label: '检查 · 写盘判断',
    detail: '走到写盘判断这一步，但禁止真正落盘，用来排查写盘判断本身的开销。',
  },
  timestamp_buffer: {
    rank: 5,
    label: '缓存 · 时间缓冲',
    detail: '读取、规范化，并带时间戳写入内存缓冲，不主动触发落盘。',
  },
  memory_only: {
    rank: 4,
    label: '缓存 · 仅内存',
    detail: '读取、规范化，只暂存在内存里，不主动落盘。',
  },
  normalize_only: {
    rank: 3,
    label: '解析 · 只规范化',
    detail: '只读取并规范化提交文本，不保存。',
  },
  read_only: {
    rank: 2,
    label: '读取 · 只读',
    detail: '只读取提交文本，不解析、不保存。',
  },
  hook_only: {
    rank: 1,
    label: '挂钩 · 最轻',
    detail: '只接入提交事件，不读取文本。',
  },
};

export const formatMs = (value: number | null | undefined) => {
  const numberValue = Number(value || 0);
  if (!Number.isFinite(numberValue)) return '0 ms';
  if (Math.abs(numberValue) >= 1000) return `${(numberValue / 1000).toFixed(2)} s`;
  if (numberValue > 0 && numberValue < 1) return '<1 ms';
  return `${Math.round(numberValue)} ms`;
};

export const formatPerfRatio = (value: number | null | undefined, denominator: number) => {
  const numberValue = Number(value || 0);
  if (!Number.isFinite(numberValue) || !Number.isFinite(denominator) || denominator <= 0) return '0%';
  return `${Math.min(100, (numberValue / denominator) * 100).toPrecision(4)}%`;
};

export const getPerfBarWidth = (value: number | null | undefined, denominator: number) => {
  const numberValue = Number(value || 0);
  if (!Number.isFinite(numberValue) || !Number.isFinite(denominator) || denominator <= 0 || numberValue <= 0) {
    return '0%';
  }
  const percent = (numberValue / denominator) * 100;
  return `${Math.max(2, Math.min(100, percent))}%`;
};

export const displayPerformanceSection = (key: string) => performanceSectionLabels[key] || key;

/** CodeYun Bench 的任务、harness、模型与运行记录。
 *
 * 运行记录由 /bench/runs/index.json 提供；这里只保留任务与两条评测轴的目录，
 * 不再内置任何示例运行或示例产物。
 */

export type BenchModality = 'ui' | 'text' | 'code'
export type BenchTaskStatus = 'ready' | 'running' | 'done'
export type BenchRunStatus = 'success' | 'failed' | 'running'

export interface BenchMaterial {
  name: string
  kind: 'image' | 'text' | 'brief' | 'pdf'
  note: string
}

export interface BenchTask {
  id: string
  title: string
  modality: BenchModality
  instruction: string
  materials: BenchMaterial[]
  status: BenchTaskStatus
}

/** 评测的两条独立轴：harness 负责怎么跑，model 负责谁来想。 */
export interface BenchHarness {
  id: string
  name: string
  version: string
  transport: string
  note: string
}

export interface BenchModel {
  id: string
  name: string
  provider: string
}

export const benchHarnesses: BenchHarness[] = [
  { id: 'claude-code', name: 'Claude Code', version: '2.1', transport: '宿主隔离', note: 'clean HOME + 空工作目录；同一运行目录可切换模型' },
  { id: 'codex-cli', name: 'Codex CLI', version: '0.166', transport: '宿主隔离', note: 'clean CODEX_HOME + 空工作目录；OpenCode Go 代理' },
  { id: 'deepseek-cli', name: 'DeepSeek CLI', version: '未接入', transport: '待配置', note: '预留 harness 轴' },
]

export const benchModels: BenchModel[] = [
  { id: 'opencode-go-deepseek-flash', name: 'DeepSeek Flash', provider: 'OpenCode Go' },
  { id: 'opencode-go-deepseek-v4-pro', name: 'DeepSeek V4 Pro', provider: 'OpenCode Go' },
  { id: 'claude-sonnet-5.5', name: 'Claude Sonnet 5.5', provider: 'Origincode' },
  { id: 'gpt-5.1-codex', name: 'GPT-5.1 Codex', provider: 'OpenAI' },
  { id: 'claude-opus-4.5', name: 'Claude Opus 4.5', provider: 'Anthropic' },
]

export function harnessById(id: string): BenchHarness | undefined {
  return benchHarnesses.find(item => item.id === id)
}

export function modelById(id: string): BenchModel | undefined {
  return benchModels.find(item => item.id === id)
}

export interface BenchRun {
  id: string
  taskId: string
  harnessId: string
  modelId: string
  harnessLabel?: string
  harnessVersion?: string
  resourceId?: string
  resourceLabel?: string
  modelLabel?: string
  agentId?: string
  agentName?: string
  effort?: string
  startedAt: string
  durationMs: number
  status: BenchRunStatus
  outputUrl: string
  notes: string
}

export const benchTasks: BenchTask[] = [{
  id: 'interface-patterns-reader',
  title: '界面设计模式',
  modality: 'ui',
  instruction: '《界面设计模式》这本书（原始 PDF 在 source/book.pdf），内容比较结构化，传统 PDF 并不是效率最高的查阅方式。把它做成一个更人性化、便捷的 HTML 静态网页工具。materials/ 提供了已经整理好的结构化素材。理解为用户解决查阅痛点的同时，交付一个排版简洁、清晰、优雅的网站：入口为 index.html，可离线打开，不依赖外部网络、npm 或构建工具；不展示原书页码和印刷目录；素材中的明显错误可以修正，但不得编造内容。',
  materials: [
    { name: 'book.json', kind: 'text', note: '11 章 / 33 节 / 125 个模式，含正文与图注' },
    { name: 'book.js', kind: 'text', note: '同一数据的浏览器全局版本 window.BOOK_DATA' },
    { name: 'figures/', kind: 'image', note: '238 张插图；5.4 人工校订，其余按 OCR 图注裁切' },
    { name: 'source/book.pdf', kind: 'pdf', note: '原始扫描件，用于核对素材瑕疵' },
  ],
  status: 'ready',
}]

/** 运行记录只从 /bench/runs/index.json 读取。 */
export const benchRuns: BenchRun[] = []

/** 真实产物用 outputUrl 加载；保留该映射只为兼容旧接口。 */
export const benchRunOutputHtml: Record<string, string> = {}

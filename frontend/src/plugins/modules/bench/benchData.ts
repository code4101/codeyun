/** CodeYun Bench 骨架的本地示例数据；字段名与后续评测接口契约保持一致。 */

export type BenchModality = 'ui' | 'text' | 'code'
export type BenchTaskStatus = 'ready' | 'running' | 'done'
export type BenchRunStatus = 'success' | 'failed' | 'running'

export interface BenchMaterial {
  name: string
  kind: 'image' | 'text' | 'brief'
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

/** 评测的两条独立轴：harness 负责怎么跑，model 负责谁来想。任意组合都可成一次 run。 */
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
  { id: 'codex-cli', name: 'Codex CLI', version: '0.58', transport: '容器', note: '需要 API key' },
  { id: 'claude-code', name: 'Claude Code', version: '2.1', transport: '容器', note: 'setup-token 或 API key' },
  { id: 'deepseek-cli', name: 'DeepSeek CLI', version: '0.9', transport: '本机', note: 'API key' },
]

export const benchModels: BenchModel[] = [
  { id: 'gpt-5.1-codex', name: 'GPT-5.1 Codex', provider: 'OpenAI' },
  { id: 'claude-opus-4.5', name: 'Claude Opus 4.5', provider: 'Anthropic' },
  { id: 'deepseek-v3.2', name: 'DeepSeek V3.2', provider: 'DeepSeek' },
  { id: 'deepseek-flash', name: 'DeepSeek Flash', provider: 'DeepSeek' },
  { id: 'claude-sonnet-5.5', name: 'Claude Sonnet 5.5', provider: 'Origincode' },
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
  startedAt: string
  durationMs: number
  status: BenchRunStatus
  outputUrl: string
  notes: string
}

export const benchTasks: BenchTask[] = [{
  id: 'task-ui-design-patterns',
  title: '界面设计模式',
  modality: 'ui',
  instruction: '根据参考界面与交互说明，产出一套可运行的界面设计模式页面：包含主视图、空状态、错误状态与窄屏布局。页面应保持清晰的信息层级，不依赖外部网络资源。',
  materials: [
    { name: 'dashboard-reference.png', kind: 'image', note: '参考主视图与侧栏层级' },
    { name: 'navigation-notes.md', kind: 'text', note: '交互流程与状态切换说明' },
    { name: 'review-checklist.md', kind: 'brief', note: '评审检查项与通过标准' },
  ],
  status: 'ready',
}]

export const benchRuns: BenchRun[] = [{
  id: 'run-ui-success',
  taskId: 'task-ui-design-patterns',
  harnessId: 'codex-cli',
  modelId: 'gpt-5.1-codex',
  startedAt: '2026-12-11T09:20:00+08:00',
  durationMs: 184000,
  status: 'success',
  outputUrl: 'inline:run-ui-success',
  notes: '完成主视图、空状态与错误状态；窄屏布局在 720px 以下自动折叠侧栏。',
}, {
  id: 'run-ui-failed',
  taskId: 'task-ui-design-patterns',
  harnessId: 'codex-cli',
  modelId: 'gpt-5.1-codex',
  startedAt: '2026-12-11T09:40:00+08:00',
  durationMs: 96000,
  status: 'failed',
  outputUrl: 'inline:run-ui-failed',
  notes: '输出缺少错误状态；窄屏预览出现横向滚动，未达到评审标准。',
}, {
  id: 'run-ui-claude-opus',
  taskId: 'task-ui-design-patterns',
  harnessId: 'claude-code',
  modelId: 'claude-opus-4.5',
  startedAt: '2026-12-11T10:05:00+08:00',
  durationMs: 142000,
  status: 'success',
  outputUrl: 'inline:run-ui-claude-opus',
  notes: '同一任务换用 Claude Code + Opus，层级与留白处理明显不同。',
}, {
  id: 'run-ui-claude-deepseek',
  taskId: 'task-ui-design-patterns',
  harnessId: 'claude-code',
  modelId: 'deepseek-v3.2',
  startedAt: '2026-12-11T10:20:00+08:00',
  durationMs: 118000,
  status: 'failed',
  outputUrl: 'inline:run-ui-claude-deepseek',
  notes: 'harness 相同、模型不同，输出稳定但缺少空状态。',
}]

/**
 * 真实接口返回 outputUrl 后由预览层加载；骨架阶段用 srcdoc 渲染内联 HTML，
 * 不引用任何外部网络资源。键与 run.id 对应。
 */
export const benchRunOutputHtml: Record<string, string> = {
  // 骨架阶段：组合不同但产物相同，仅用于验证“同任务 × 不同 harness/model”的浏览流程。
  'run-ui-claude-opus': '', 'run-ui-claude-deepseek': '',
  'run-ui-success': `<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>界面设计模式 · 输出预览</title>
  <style>
    :root { color-scheme: light; }
    * { box-sizing: border-box; }
    body { margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft YaHei", sans-serif; color: #273447; background: #f7f9fb; }
    .frame { display: grid; grid-template-columns: 210px minmax(0, 1fr); min-height: 100vh; }
    aside { padding: 26px 18px; border-right: 1px solid #e4e9ef; background: #fff; }
    .brand { font-size: 11px; font-weight: 600; letter-spacing: .12em; text-transform: uppercase; color: #657286; }
    nav { display: flex; flex-direction: column; gap: 2px; margin-top: 26px; }
    nav a { padding: 8px 10px; border-radius: 5px; color: #4b5a6d; text-decoration: none; font-size: 13px; }
    nav a.active { background: #e4eefc; color: #1f5fbe; }
    main { padding: 42px 48px 56px; }
    .eyebrow { font-size: 11px; letter-spacing: .1em; text-transform: uppercase; color: #657286; }
    h1 { margin: 8px 0 10px; font-size: 30px; line-height: 1.2; font-weight: 600; color: #172033; }
    .lede { max-width: 620px; margin: 0 0 34px; color: #657286; line-height: 1.7; font-size: 14px; }
    .grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; max-width: 900px; }
    .panel { min-height: 150px; padding: 18px 20px; border: 1px solid #e4e9ef; border-radius: 8px; background: #fff; }
    .panel h2 { margin: 0 0 8px; font-size: 14px; font-weight: 600; color: #172033; }
    .panel p { margin: 0; color: #657286; font-size: 12px; line-height: 1.7; }
    .panel.empty { border-style: dashed; display: grid; place-items: center; text-align: center; }
    .panel.error { border-color: #f0c7c2; background: #fff7f5; }
    .panel.error h2 { color: #a33725; }
    .status { display: inline-flex; align-items: center; gap: 6px; margin-top: 12px; font-size: 11px; color: #1f7a4d; }
    .status::before { content: ""; width: 7px; height: 7px; border-radius: 50%; background: currentColor; }
    @media (max-width: 720px) {
      .frame { grid-template-columns: 1fr; }
      aside { display: none; }
      main { padding: 26px 18px 40px; }
      .grid { grid-template-columns: 1fr; }
    }
  </style>
</head>
<body>
  <div class="frame">
    <aside>
      <div class="brand">Patterns</div>
      <nav>
        <a class="active" href="#">总览</a>
        <a href="#">空状态</a>
        <a href="#">错误状态</a>
        <a href="#">响应式</a>
      </nav>
    </aside>
    <main>
      <div class="eyebrow">界面设计模式 · 示例输出</div>
      <h1>把状态放进同一个阅读框架</h1>
      <p class="lede">主视图、空状态与错误状态共用一套间距和字号层级；窄屏下侧栏收起，内容保持单列阅读。</p>
      <div class="grid">
        <section class="panel">
          <h2>主视图</h2>
          <p>任务、运行与结果按阅读顺序排列，主要操作保持在内容附近。</p>
          <span class="status">通过</span>
        </section>
        <section class="panel empty">
          <div>
            <h2>空状态</h2>
            <p>还没有运行记录。选择任务后开始第一次评测。</p>
          </div>
        </section>
        <section class="panel error">
          <h2>错误状态</h2>
          <p>运行失败时保留错误摘要和重试入口，不覆盖已有结果。</p>
        </section>
        <section class="panel">
          <h2>响应式</h2>
          <p>720px 以下折叠侧栏；列表与正文改为单列，避免横向滚动。</p>
        </section>
      </div>
    </main>
  </div>
</body>
</html>`,
  'run-ui-failed': `<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>界面设计模式 · 输出预览</title>
  <style>
    :root { color-scheme: light; }
    * { box-sizing: border-box; }
    body { margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft YaHei", sans-serif; color: #273447; background: #fff; }
    main { max-width: 760px; margin: 0; padding: 42px 40px; }
    .eyebrow { font-size: 11px; letter-spacing: .1em; text-transform: uppercase; color: #a33725; }
    h1 { margin: 10px 0 12px; font-size: 26px; font-weight: 600; color: #172033; }
    p { margin: 0 0 18px; color: #657286; line-height: 1.7; font-size: 14px; }
    ul { margin: 0; padding: 0; list-style: none; border-top: 1px solid #e4e9ef; }
    li { display: flex; gap: 12px; padding: 11px 0; border-bottom: 1px solid #e4e9ef; font-size: 13px; }
    li span:first-child { flex: 0 0 48px; color: #a33725; font-size: 11px; }
    .note { margin-top: 26px; padding: 14px 16px; border-left: 2px solid #d9a19a; color: #7a4a43; background: #fff7f5; font-size: 12px; line-height: 1.7; }
  </style>
</head>
<body>
  <main>
    <div class="eyebrow">运行未通过</div>
    <h1>输出缺少可评审的错误状态</h1>
    <p>预览保留了已生成的主视图，但错误状态与窄屏适配未达到评审标准，因此本次运行标记为失败。</p>
    <ul>
      <li><span>缺失</span><span>错误状态没有独立视图，失败信息只出现在控制台。</span></li>
      <li><span>缺失</span><span>窄屏下主内容宽度超过视口，出现横向滚动。</span></li>
      <li><span>保留</span><span>主视图的空状态与信息层级可以继续复用。</span></li>
    </ul>
    <div class="note">真实接口接通后，这里会加载 outputUrl 指向的产物；骨架阶段使用内联 HTML，方便离线检查评审流程。</div>
  </main>
</body>
</html>`,
}

benchRunOutputHtml['run-ui-claude-opus'] = benchRunOutputHtml['run-ui-success']
benchRunOutputHtml['run-ui-claude-deepseek'] = benchRunOutputHtml['run-ui-failed']

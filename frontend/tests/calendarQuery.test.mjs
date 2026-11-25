import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import test from 'node:test'
import { build } from 'esbuild'

const code = await build({
  stdin: {
    contents: `
      export * from './src/standard/notes/center/calendarQueryPlan'
      export * from './src/standard/notes/center/calendarQueryController'
      export * from './src/standard/notes/center/calendarViewState'
    `,
    resolveDir: fileURLToPath(new URL('../', import.meta.url)),
  },
  alias: { '@': fileURLToPath(new URL('../src', import.meta.url)) },
  bundle: true, write: false, platform: 'node', format: 'cjs', packages: 'external',
  plugins: [{
    name: 'no-network',
    setup(builder) {
      builder.onResolve({ filter: /^@\/api$/ }, () => ({ path: 'api', namespace: 'fixture' }))
      builder.onLoad({ filter: /^api$/, namespace: 'fixture' }, () => ({ contents: 'export default {}' }))
    },
  }],
})
const module = { exports: {} }
new Function('require', 'module', 'exports', code.outputFiles[0].text)(
  createRequire(new URL('../package.json', import.meta.url)), module, module.exports,
)
const { buildCalendarQueryPlan, createCalendarQueryController, createCalendarViewState } = module.exports
const all = { default: true, rules: [] }
const source = {
  action: 'exclude', matcher: { kind: 'field', field: 'custom_fields.wechat_daily_source', op: 'eq', value: 'fixture' },
}
const forYear = (year, overrides = {}) => buildCalendarQueryPlan({
  scale: 'year', startTs: new Date(year, 0, 1).getTime(), endTs: new Date(year + 1, 0, 1).getTime(),
  year, volumeId: '', eraVolumes: [], limit: 1, data: all, view: all, fixedData: [source],
  fixedView: { default: true, rules: [source] }, ...overrides,
})

test('summary and fallback both clamp the period and apply mandatory source rules', () => {
  const summary = forYear(2026)
  assert.equal(summary.summary.buckets.length, 12)
  assert.equal(summary.summary.buckets[0].start_at, new Date(2026, 0, 1).getTime() / 1000)
  assert.equal(summary.summary.buckets[11].end_at, (new Date(2027, 0, 1).getTime() - 1) / 1000)
  assert.equal(summary.summary.query.program.select.rules.at(-1).matcher.value, 'fixture')
  const unrestrictedInclude = { action: 'include', matcher: { kind: 'field', field: 'weight', op: 'ge', value: 1 } }
  const scan = forYear(2026, { data: { default: true, rules: [unrestrictedInclude] } })
  assert.equal(scan.summary, null)
  const rules = scan.request.program.select.rules
  assert.equal(rules.at(-2).action, 'filter')
  assert.equal(rules.at(-2).matcher.field, 'start_at')
  assert.equal(rules.at(-1).matcher.value, 'fixture')
})

test('period and account changes abort stale reads and preserve only current pagination', async () => {
  let plan = forYear(2025)
  const pending = []
  const query = createCalendarQueryController({
    owner: 'calendar-fixture-1',
    getPlan: () => plan,
    isActive: () => true,
    onInactive: () => {},
    fetchSummary: (request, signal) => new Promise(resolve => pending.push({ request, signal, resolve })),
    queryTab: async () => undefined,
    applyTab: () => {},
    notice: () => {},
  })
  const respond = (read, id) => read.resolve({
    buckets: [{ key: read.request.buckets[0].key, nodes: [{ id }], total_nodes: 3 }], nodes: [], total_nodes: 3,
  })
  try {
    const first = query.refresh()
    plan = forYear(2026)
    query.changePlan(plan.key)
    const next = query.refresh()
    assert.equal(pending[0].signal.aborted, true)
    respond(pending[1], 6)
    await next
    respond(pending[0], 5)
    await first
    const key = plan.summary.buckets[0].key
    assert.deepEqual(Object.keys(query.getSnapshot().buckets), [key])

    const page = query.loadMore(key)
    assert.deepEqual(pending[2].request.buckets[0].exclude_ids, [6])
    query.changeOwner('calendar-fixture-2')
    assert.equal(pending[2].signal.aborted, true)
    respond(pending[2], 7)
    await page
    assert.deepEqual(query.getSnapshot().buckets, {})
    assert.equal(query.getSnapshot().loadingMore.size, 0)
    const fresh = query.refresh()
    respond(pending[3], 8)
    await fresh
    assert.deepEqual(query.getSnapshot().buckets[key].nodes, [{ id: 8 }])
  } finally { query.dispose() }
})

test('old calendar preferences restore and a drill-down publishes one complete period', () => {
  const data = new Map([
    ['codeyun.notes.calendar-layout.v1', 'compact'],
    ['codeyun.notes.month-label-width.v1:owner', '280'],
  ])
  const storage = { getItem: key => data.get(key) ?? null, setItem: (key, value) => data.set(key, value) }
  const persisted = []
  const navigated = []
  const options = { storage, persistTab: patch => persisted.push(patch), onNavigate: () => navigated.push(true),
    saved: { calendarScale: 'overview', currentMonth: '2026-03-16T00:00:00', yearMonthVisibleLimit: 99 } }
  const state = createCalendarViewState({ owner: 'owner', ...options })
  const observed = []
  const stop = state.subscribe(() => observed.push(state.getSnapshot()))
  assert.equal(state.getSnapshot().scale, 'era')
  assert.equal(state.getSnapshot().layout, 'expanded')
  assert.equal(state.getSnapshot().compact, true)
  assert.equal(state.getSnapshot().width, 280)
  assert.equal(state.getSnapshot().yearMonthVisibleLimit, 24)

  state.openMonth(2025, 10)
  assert.equal(observed.length, 1)
  assert.equal(observed[0].scale, 'month')
  assert.equal(observed[0].month.getMonth(), 10)
  assert.deepEqual(persisted, [{ calendarScale: 'month', currentMonth: new Date(2025, 10, 1).toISOString() }])
  assert.equal(navigated.length, 1)
  state.setWidth(310)
  assert.equal(data.get('codeyun.notes.month-label-width.v1:owner'), '310')
  assert.equal(createCalendarViewState({ owner: 'other', ...options }).getSnapshot().width, 118)
  stop()
})

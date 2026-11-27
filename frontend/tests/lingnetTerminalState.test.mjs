import assert from 'node:assert/strict'
import { resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import test from 'node:test'
import { build } from 'esbuild'
import { JSDOM } from 'jsdom'

const web = resolve(fileURLToPath(new URL('.', import.meta.url)), '../../../lingnet/lingnet/web')
let importedStateBundles = 0
async function importStateModule(entry) {
  const bundle = await build({
    entryPoints: [resolve(web, entry)], bundle: true, write: false, format: 'esm', platform: 'node',
    external: ['vue', '@vue/*'], metafile: true,
  })
  assert.deepEqual(Object.values(bundle.metafile.outputs).flatMap(output => output.imports), [])
  return import(`data:text/javascript;base64,${Buffer.from(bundle.outputFiles[0].contents).toString('base64')}#state-test-${++importedStateBundles}`)
}
const { createTerminalSession } = await importStateModule('terminalSessionState.ts')

function setup() {
  const requested = []
  let resolvePlan
  const planResponse = new Promise(resolve => { resolvePlan = resolve })
  const original = { id: 'one', status: 'idle', control: true }
  const state = createTerminalSession(original, {
    api: {
      planOutbox: async (agent, id) => { requested.push([agent, id]); return planResponse },
      outbox: async () => ({ items: [], paused: false }),
    },
    feedback: { notify: () => assert.fail('unexpected feedback') },
    outbox: { getItems: () => [] },
    sendBehavior: () => 'queue',
    afterRender: async () => {},
  })
  return { state, original, requested, resolvePlan }
}

test('a queued-plan result cannot repopulate the view after switching sessions and returning', async () => {
  const { state, original, requested, resolvePlan } = setup()
  const planning = state.startPlan()
  state.updateSession({ ...original, id: 'two' })
  state.updateSession(original)
  resolvePlan({ id: 'stale' })
  await planning
  assert.deepEqual(requested, [['claude-code', original.id]])
  assert.equal(state.getSnapshot().plan, null)
})

test('read-only control suppresses planning and invalidates results from a previous grant', async () => {
  const { state, original, requested, resolvePlan } = setup()
  const planning = state.startPlan()
  state.updateSession({ ...original, control: false })
  await state.startPlan()
  state.updateSession(original)
  resolvePlan({ id: 'stale' })
  await planning
  assert.deepEqual(requested, [['claude-code', original.id]])
  assert.equal(state.getSnapshot().plan, null)
})

test('the browser terminal observes queue and preference updates from another tab', async () => {
  const { window } = new JSDOM('', { url: 'https://terminal.test/' })
  globalThis.window = window
  globalThis.localStorage = window.localStorage
  let state
  try {
    const { createBrowserTerminalSession } = await importStateModule('terminalSessionBrowser.ts')
    state = createBrowserTerminalSession({ id: 'one', status: 'busy', control: true }, {
      api: {}, feedback: { notify() {} }, afterRender: async () => {},
    })
    const pending = { id: 'pending', channel: 'terminal', session_id: 'one', ai: 'claude-code' }
    function updateFromOtherTab(key, value) {
      window.localStorage.setItem(key, value)
      window.dispatchEvent(new window.StorageEvent('storage', { key, newValue: value }))
    }
    assert.match(state.getSnapshot().placeholder, /运行中发送会排队/)
    updateFromOtherTab('lingnet:send-behavior', 'steer')
    assert.match(state.getSnapshot().placeholder, /运行中发送将引导当前一轮/)
    updateFromOtherTab('lingnet:local-outbox', JSON.stringify([pending, { ...pending, id: 'other', session_id: 'two' }]))
    assert.deepEqual(state.getSnapshot().localQueued, [pending])
  } finally {
    state?.dispose()
    window.close()
    delete globalThis.window
    delete globalThis.localStorage
  }
})

test('terminal browser sends stay with their account even across a pending acknowledgement', async () => {
  const { window } = new JSDOM('', { url: 'https://terminal.test/' })
  globalThis.window = window
  globalThis.localStorage = window.localStorage
  let state
  try {
    const key = 'lingnet:local-outbox'
    const existing = { id: 'mine', owner: '17', ai: 'claude-code', channel: 'terminal', session_id: 'one',
      text: '之前的输入', attachments: [], steer: false, options: {} }
    const other = { ...existing, id: 'other', owner: '23' }
    window.localStorage.setItem(key, JSON.stringify([other, existing]))
    const { createBrowserTerminalSession } = await importStateModule('terminalSessionBrowser.ts')
    const acknowledgement = Promise.withResolvers()
    const sent = []
    let owner = '17'
    state = createBrowserTerminalSession({ id: 'one', status: 'idle', control: true }, {
      api: {
        outboxOwner: () => owner,
        addOutbox: async (_ai, _sid, item) => { sent.push([owner, item.id]); return acknowledgement.promise },
      },
      feedback: { notify: () => assert.fail('unexpected feedback') }, afterRender: async () => {},
    })
    assert.deepEqual(state.getSnapshot().localQueued.map(item => item.id), ['mine'])
    state.drop('other')
    state.composerBindings.input('同一账号的第二条')
    state.composerBindings.keydown(new window.KeyboardEvent('keydown', { key: 'Enter' }))
    const pending = JSON.parse(window.localStorage.getItem(key)).find(item => item.text === '同一账号的第二条')
    assert.equal(pending.owner, '17')
    assert.deepEqual(sent, [['17', 'mine']])

    owner = '23'
    acknowledgement.resolve({ item: null })
    await new Promise(resolve => setImmediate(resolve))
    assert.deepEqual(sent, [['17', 'mine']])
    state.drop(pending.id)
    assert.deepEqual(JSON.parse(window.localStorage.getItem(key)).map(item => item.id), ['other', pending.id])
    assert.deepEqual(state.getSnapshot().localQueued.map(item => item.id), ['other'])
  } finally {
    state?.dispose()
    window.close()
    delete globalThis.window
    delete globalThis.localStorage
  }
})

test('a message observes attachment completion through its TypeScript store', async () => {
  const { createMessageItem } = await importStateModule('chat/messageItemState.ts')
  const upload = Promise.withResolvers()
  let reads = 0
  const message = { item: { key: 'one', kind: 'user', text: '提问 [Image #1]', files: [
    { name: 'photo.png', path: 'stored/photo.png' }, { name: 'notes.txt', path: 'stored/notes.txt' },
  ] } }
  const model = createMessageItem(() => message, () => {}, {
    api: { chatUploadBlob: () => { reads++; return upload.promise }, exchangeRates: async () => { throw new Error('offline') } },
    feedback: null, excerpts: () => null, isActive: () => true, uiFeedback: { notify() {} }, errorMessage: String,
  })
  const completed = Promise.withResolvers()
  const unsubscribe = model.subscribe(completed.resolve)
  const stop = model.start()
  try {
    const before = model.readView()
    assert.deepEqual(before.user.images, [''])
    assert.equal(before.user.files[0].name, 'notes.txt')
    assert.deepEqual(before.pieces.at(-1), { image: 0, label: '[Image #1]' })
    assert.deepEqual(before.looseImages, [])
    upload.resolve(new Blob(['image fixture'], { type: 'image/png' }))
    await completed.promise
    const image = model.readView().user.images[0]
    assert.match(image, /^blob:/)
    assert.equal(reads, 1)
    URL.revokeObjectURL(image)
  } finally {
    unsubscribe()
    stop()
  }
})

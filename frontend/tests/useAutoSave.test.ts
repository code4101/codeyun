import assert from 'node:assert/strict'
import test from 'node:test'
import { createRenderer, defineComponent } from 'vue'
import { createAutoSave } from '../src/utils/autoSave.ts'
import { useAutoSave } from '../src/utils/useAutoSave.ts'

test('pagehide captures the current editor value before dispatching keepalive', (t) => {
  const browser = new EventTarget()
  for (const [name, value] of [['window', browser], ['document', new EventTarget()]] as const) {
    const previous = Object.getOwnPropertyDescriptor(globalThis, name)
    Object.defineProperty(globalThis, name, { configurable: true, value })
    t.after(() => previous ? Object.defineProperty(globalThis, name, previous) : Reflect.deleteProperty(globalThis, name))
  }
  const kept: string[] = []
  const save = createAutoSave<{ text: string }>({
    equals: (a, b) => a.text === b.text,
    save: async () => assert.fail('The pagehide path must use keepalive'),
    beforePageHideSave: () => { save.markDirty({ text: 'last keystroke' }) },
    saveOnPageHide: snapshot => { kept.push(snapshot.text) },
  })
  save.start()
  try {
    save.loadSnapshot({ text: 'saved value' })
    browser.dispatchEvent(new Event('pagehide'))
    assert.deepEqual(kept, ['last keystroke'])
  } finally {
    save.dispose({ flush: false })
  }
})

test('offline drafts retry in the background and reconnect saves the latest edit serially', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const browser = new EventTarget()
  const storage = new Map<string, string>()
  Object.assign(browser, { localStorage: {
    getItem: (key: string) => storage.get(key) ?? null,
    setItem: (key: string, value: string) => storage.set(key, value),
    removeItem: (key: string) => storage.delete(key),
  } })
  const oldWindow = Object.getOwnPropertyDescriptor(globalThis, 'window')
  const oldDocument = Object.getOwnPropertyDescriptor(globalThis, 'document')
  Object.defineProperty(globalThis, 'window', { configurable: true, value: browser })
  Object.defineProperty(globalThis, 'document', { configurable: true, value: new EventTarget() })
  t.after(() => {
    for (const [key, descriptor] of [['window', oldWindow], ['document', oldDocument]] as const) {
      if (descriptor) Object.defineProperty(globalThis, key, descriptor)
      else Reflect.deleteProperty(globalThis, key)
    }
  })
  let offline = true
  let release: (() => void) | undefined
  const attempts: string[] = []
  let autoSave!: ReturnType<typeof useAutoSave<{ text: string }>>
  const renderer = createRenderer<any, any>({
    patchProp() {}, insert() {}, remove() {}, setText() {}, setElementText() {},
    createElement: () => ({}), createText: () => ({}), createComment: () => ({}),
    parentNode: () => null, nextSibling: () => null,
  })
  const app = renderer.createApp(defineComponent({ setup() {
    autoSave = useAutoSave({
      debounceMs: 2000, retryDelayMs: 1500, storageKey: () => 'draft',
      equals: (a: { text: string }, b) => a.text === b.text,
      save: async snapshot => {
        attempts.push(snapshot.text)
        if (offline) throw new Error('offline')
        await new Promise<void>(resolve => { release = resolve })
        return snapshot
      },
    })
    return () => null
  } }))
  app.mount({})
  t.after(() => app.unmount())
  const settle = async () => { for (let i = 0; i < 12; i++) await Promise.resolve() }
  autoSave.loadSnapshot({ text: '' })
  autoSave.markDirty({ text: 'first' })
  assert.equal(JSON.parse(storage.get('draft')!).snapshot.text, 'first')
  t.mock.timers.tick(2000)
  await settle()
  assert.equal(autoSave.saveStatus.value, 'unsaved')
  t.mock.timers.tick(1500)
  await settle()
  assert.deepEqual(attempts, ['first', 'first'])
  offline = false
  browser.dispatchEvent(new Event('online'))
  await settle()
  autoSave.markDirty({ text: 'latest' })
  release!()
  await settle()
  assert.equal(attempts.at(-1), 'latest')
  assert.equal(JSON.parse(storage.get('draft')!).snapshot.text, 'latest')
  release!()
  await settle()
  assert.equal(autoSave.saveStatus.value, 'saved')
  assert.equal(storage.has('draft'), false)
  browser.dispatchEvent(new Event('online'))
  await settle()
  assert.equal(attempts.length, 4)
})

test('returning to the current baseline during a save persists the last edit', async () => {
  const attempts: string[] = []
  let releaseFirst!: () => void
  const firstRequest = new Promise<void>(resolve => { releaseFirst = resolve })
  const autosave = createAutoSave({
    equals: (left: { title: string }, right) => left.title === right.title,
    async save(snapshot) {
      attempts.push(snapshot.title)
      if (attempts.length === 1) await firstRequest
      return snapshot
    },
  })

  autosave.loadSnapshot({ title: 'original' })
  autosave.markDirty({ title: 'edited' })
  const saving = autosave.flush()
  autosave.markDirty({ title: 'original' })
  assert.equal(autosave.hasUnsavedChanges(), true)
  const savingLatest = autosave.flush()
  releaseFirst()

  assert.equal(await saving, true)
  assert.equal(await savingLatest, true)
  assert.deepEqual(attempts, ['edited', 'original'])
  assert.equal(autosave.hasUnsavedChanges(), false)
})

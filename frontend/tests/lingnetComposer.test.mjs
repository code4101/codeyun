import assert from 'node:assert/strict'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import test, { after } from 'node:test'
import { build } from 'esbuild'
import { JSDOM } from 'jsdom'

// Exercise the shared session controller's native textarea bindings in isolation.
const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const chatSource = path.resolve(frontend, '../../lingnet/lingnet/web/chat')
const dom = new JSDOM('<body><div id="app"></div></body>', { url: 'https://composer.test/', pretendToBeVisual: true })
for (const name of ['window', 'document', 'Element', 'HTMLElement', 'HTMLTextAreaElement', 'SVGElement', 'Node', 'localStorage']) {
  Object.defineProperty(globalThis, name, { configurable: true, value: dom.window[name] })
}
Object.defineProperty(globalThis, 'navigator', { configurable: true, value: dom.window.navigator })
globalThis.getComputedStyle = dom.window.getComputedStyle.bind(dom.window)
globalThis.requestAnimationFrame = dom.window.requestAnimationFrame.bind(dom.window)
globalThis.cancelAnimationFrame = dom.window.cancelAnimationFrame.bind(dom.window)
globalThis.CSS = { supports: () => false }
// Keep DOM timers compatible with the component's global clearTimeout/Interval.
dom.window.setTimeout = setTimeout
dom.window.clearTimeout = clearTimeout
dom.window.setInterval = setInterval
dom.window.clearInterval = clearInterval
dom.window.matchMedia = () => ({ matches: false, addEventListener() {}, removeEventListener() {} })
dom.window.HTMLElement.prototype.scrollTo = function ({ top }) { this.scrollTop = top }
const { createApp, h, nextTick, reactive } = await import('vue')

const calls = []
globalThis.__lingnetComposerApi = {
  cacheScope: 'composer-test',
  exchangeRates: async () => ({ base: 'USD', rates: { CNY: 7 }, rate_date: '2026-01-01' }),
  modelPreferences: async () => ({ resource: null, resources: {} }),
  chatChannels: async () => ({ channels: [], auto: {} }),
  chatSessionSettings: async () => ({ settings: { model: '', effort: '', resource: '', permission_mode: 'read-only' } }),
  chatGoal: async () => ({ goal: null }),
  chatItems: async () => ({ items: [], start: 0, active_run: null }),
  outbox: async () => ({ items: [], paused: false }),
  listRuns: async () => [],
  addOutbox: async (...args) => { calls.push(['addOutbox', ...args]); return { item: { state: 'queued' }, run: null } },
}

const compiled = await build({
  stdin: { resolveDir: chatSource, contents: `
    import { defineComponent, h } from 'vue'
    import { useChatSession } from '../standalone/conversation/chatSessionVue'
    export { UI_FEEDBACK } from '../uiFeedback'
    export default defineComponent({
      props: ['sessionId', 'info'],
      setup(props) {
        const state = useChatSession(props, () => {})
        const bindings = state.composerFieldBindings
        let current
        let detach
        const attach = field => {
          if (current === field) return
          detach?.()
          current = field
          detach = field ? bindings.attach(field) : undefined
        }
        return () => h('div', { ref: state.chatRoot }, [h('textarea', {
          ref: attach, disabled: state.restoringDraft.value,
          onInput: bindings.input, onKeydown: bindings.keydown, onPaste: bindings.paste,
          onCompositionstart: bindings.compositionStart, onCompositionend: bindings.compositionEnd,
        })])
      },
    })
  ` }, bundle: true, write: false, format: 'esm', platform: 'node',
  loader: { '.css': 'empty' },
  nodePaths: [path.join(frontend, 'node_modules')],
  plugins: [{ name: 'real-lingnet-composer', setup(builder) {
    builder.onResolve({ filter: /^vue$/ }, () => ({ path: pathToFileURL(path.join(frontend, 'node_modules/vue/index.mjs')).href, external: true }))
    builder.onResolve({ filter: /^#lingnet-ui-feedback-fallback$/ }, () => ({ path: path.join(frontend, 'src/plugins/modules/lingnet/standaloneUiFeedback.ts') }))
    builder.onResolve({ filter: /(^|\/)api$/ }, () => ({ path: 'api', namespace: 'composer-fixture' }))
    builder.onLoad({ filter: /.*/, namespace: 'composer-fixture' }, () => ({
      contents: 'export const useApi = () => globalThis.__lingnetComposerApi; export const errorMessage = error => String(error);',
      loader: 'js',
    }))
  } }],
})
const { default: ChatView, UI_FEEDBACK } = await import(`data:text/javascript;base64,${Buffer.from(compiled.outputFiles[0].text).toString('base64')}`)
const tick = async () => { await nextTick(); await new Promise(resolve => setTimeout(resolve, 0)); await nextTick() }
after(() => { dom.window.close(); delete globalThis.__lingnetComposerApi })

async function mount(t, name, text = '') {
  localStorage.clear()
  calls.length = 0
  const key = `lingnet:chat:composer-test:draft:${name}`
  if (text) localStorage.setItem(key, text)
  const props = reactive({
    sessionId: name,
    info: { id: 'composer-test', label: 'Test', cwd: '', models: [], default_mode: 'read-only', permission_modes: { 'read-only': '只读' }, capabilities: { feedback: false } },
  })
  const app = createApp({ render: () => h(ChatView, props) })
  app.provide(UI_FEEDBACK, { notify() {}, async confirm() { return false } })
  app.mount('#app')
  t.after(() => app.unmount())
  await tick()
  // The production desktop autofocus runs once after mount; it is unrelated to
  // subsequent IME transactions and must finish before cursor assertions.
  await new Promise(resolve => setTimeout(resolve, 110))
  const field = document.querySelector('textarea')
  assert.ok(field)
  assert.equal(field.disabled, false)
  assert.equal(field.value, text)
  field.style.border = '0px'
  return { field, key, props }
}

function input(field, inputType, data = null, isComposing = false) {
  field.dispatchEvent(new dom.window.InputEvent('input', { bubbles: true, inputType, data, isComposing }))
}
function composition(field, type, data = '') {
  field.dispatchEvent(new dom.window.CompositionEvent(type, { bubbles: true, data }))
}
function before(field, inputType, data = null) {
  const event = new dom.window.InputEvent('beforeinput', { bubbles: true, cancelable: true, inputType, data })
  field.dispatchEvent(event)
  assert.equal(event.defaultPrevented, false, `${inputType} must retain native editing`)
}
function keyboard(field, options) {
  const event = new dom.window.KeyboardEvent('keydown', { bubbles: true, cancelable: true, key: 'Enter', ...options })
  field.dispatchEvent(event)
  return event
}
function observeWrites(field) {
  const descriptor = Object.getOwnPropertyDescriptor(dom.window.HTMLTextAreaElement.prototype, 'value')
  const writes = []
  Object.defineProperty(field, 'value', {
    configurable: true,
    get() { return descriptor.get.call(this) },
    set(value) { writes.push(value); descriptor.set.call(this, value) },
  })
  return { writes, nativeValue(value) { descriptor.set.call(field, value) } }
}

test('whole speech rewrite replaces every old character and persists the exact native value', async t => {
  const { field, key } = await mount(t, 'rewrite', '1234，123344445555\n尾部旧文字。')
  const { writes, nativeValue } = observeWrites(field)
  const result = '12345\n完整模块整理与解耦。'
  field.select()
  before(field, 'deleteContentBackward')
  nativeValue('')
  input(field, 'deleteContentBackward')
  before(field, 'insertReplacementText', result)
  nativeValue(result)
  field.setSelectionRange(3, 3)
  input(field, 'insertReplacementText', result)
  await tick()
  assert.equal(field.value, result)
  assert.equal(localStorage.getItem(key), result)
  assert.deepEqual(writes, [], 'input handlers must not replay text into the field')
  assert.deepEqual([field.selectionStart, field.selectionEnd], [3, 3])
})

for (const order of ['end-before-final-input', 'final-input-before-end']) {
  test(`composition commits without replay or cursor reset: ${order}`, async t => {
    const { field, key, props } = await mount(t, order, '原有正文')
    const { writes, nativeValue } = observeWrites(field)
    composition(field, 'compositionstart')
    nativeValue('原有正文临时识别句子句子')
    input(field, 'insertCompositionText', '临时识别句子句子', true)
    assert.equal(localStorage.getItem(key), '原有正文', 'intermediate composition is not persisted')
    const result = '原有正文，整理后的句子。'
    if (order === 'end-before-final-input') composition(field, 'compositionend', '整理后的句子。')
    nativeValue(result)
    field.setSelectionRange(4, 7, 'backward')
    input(field, 'insertText', '整理后的句子。', order === 'final-input-before-end')
    if (order === 'final-input-before-end') composition(field, 'compositionend', '整理后的句子。')
    // An ordinary reactive re-render must not restore a stale model value.
    props.readonly = true
    await tick()
    props.readonly = false
    await tick()
    assert.equal(field.value, result)
    assert.equal(localStorage.getItem(key), result)
    assert.deepEqual(writes, [])
    assert.deepEqual([field.selectionStart, field.selectionEnd, field.selectionDirection], [4, 7, 'backward'])
  })
}

test('plain text paste remains native, including a multiline replacement selection', async t => {
  const { field, key } = await mount(t, 'paste', '前缀旧文本后缀')
  const { writes } = observeWrites(field)
  const clipboardText = '新内容\n第二行'
  field.setSelectionRange(2, 5)
  const paste = new dom.window.Event('paste', { bubbles: true, cancelable: true })
  Object.defineProperty(paste, 'clipboardData', { value: { files: [], getData: format => format === 'text/plain' ? clipboardText : '' } })
  field.dispatchEvent(paste)
  assert.equal(paste.defaultPrevented, false)
  // jsdom has no OS clipboard default action; supply only that browser edit.
  field.setRangeText(clipboardText, field.selectionStart, field.selectionEnd, 'end')
  input(field, 'insertFromPaste', clipboardText)
  await tick()
  assert.equal(field.value, '前缀新内容\n第二行后缀')
  assert.equal(localStorage.getItem(key), field.value)
  assert.deepEqual(writes, [])
})

test('composition Enter, isComposing and Android keyCode 229 never submit', async t => {
  const { field, key } = await mount(t, 'enter', '待提交的正文')
  composition(field, 'compositionstart')
  assert.equal(keyboard(field, {}).defaultPrevented, false)
  composition(field, 'compositionend', '')
  assert.equal(keyboard(field, { isComposing: true }).defaultPrevented, false)
  assert.equal(keyboard(field, { keyCode: 229 }).defaultPrevented, false)
  await tick()
  assert.equal(localStorage.getItem('lingnet:local-outbox'), null)
  assert.deepEqual(calls, [])
  assert.equal(localStorage.getItem(key), '待提交的正文')
  // Positive control: ordinary desktop Enter really reaches the submit path.
  assert.equal(keyboard(field, {}).defaultPrevented, true)
  await tick()
  assert.equal(calls.filter(call => call[0] === 'addOutbox').length, 1)
})

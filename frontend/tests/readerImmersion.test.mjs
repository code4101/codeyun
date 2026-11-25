import assert from 'node:assert/strict'
import test from 'node:test'
import { fileURLToPath } from 'node:url'
import { build } from 'esbuild'
import { JSDOM } from 'jsdom'

const result = await build({ entryPoints: [fileURLToPath(new URL('../src/standard/library/library/readerImmersion.ts', import.meta.url))],
  bundle: true, write: false, format: 'esm' })
const { createReaderImmersion } = await import(`data:text/javascript;base64,${Buffer.from(result.outputFiles[0].text).toString('base64')}`)

function fixture() {
  const { window } = new JSDOM('<article><p>正文</p><textarea></textarea><button class="immersion-handle">阅读</button></article>',
    { url: 'https://reader.example' })
  const root = window.document.querySelector('article')
  let fullscreen = null, exits = 0, resize, released = false
  Object.defineProperty(window.document, 'fullscreenElement', { get: () => fullscreen })
  window.document.exitFullscreen = async () => { exits++; fullscreen = null }
  Object.assign(globalThis, { window, document: window.document, Element: window.Element, localStorage: window.localStorage,
    ResizeObserver: class {
      constructor(callback) { resize = width => callback([{ contentRect: { width } }]) }
      observe() {}
      disconnect() { released = true }
    },
  })
  const reader = createReaderImmersion(() => root)
  reader.mount()
  return { reader, root, window, fullscreen: value => { fullscreen = value }, resize: width => resize(width),
    exits: () => exits, released: () => released }
}

test('reuses saved page layout and computes facing pages from the mounted reading width', async () => {
  const { reader, resize, released } = fixture()
  let notifications = 0
  const stop = reader.subscribe(() => notifications++)
  reader.setLayout('double')
  await reader.enter()
  resize(759)
  assert.equal(reader.getSnapshot().columns, 1)
  resize(760)
  assert.equal(reader.getSnapshot().columns, 2)
  assert.equal(createReaderImmersion(() => null).getSnapshot().layout, 'double')
  assert.equal(localStorage.getItem('codeyun.reader.pageLayout'), 'double')
  stop()
  reader.dispose()
  assert.equal(reader.getSnapshot().active, false)
  assert.equal(reader.getSnapshot().columns, 1)
  assert.equal(released(), true)
  assert.ok(notifications >= 3)
})

test('wheel turns a spread and closes controls, while inputs and zoom gestures keep their behavior', async () => {
  const { reader, root } = fixture()
  const turns = []
  reader.setTurn(value => turns.push(value))
  await reader.enter()
  reader.setControls(true)
  const wheel = (selector, modifiers = {}) => {
    let cancelled = false
    reader.wheel({ target: root.querySelector(selector), deltaX: 0, deltaY: 120, deltaMode: 0,
      preventDefault() { cancelled = true }, stopPropagation() {}, ...modifiers })
    return cancelled
  }
  assert.equal(wheel('textarea'), false)
  assert.equal(wheel('p', { ctrlKey: true }), false)
  assert.equal(reader.getSnapshot().controlsExpanded, true)
  assert.equal(wheel('p'), true)
  assert.deepEqual(turns, [1])
  assert.equal(reader.getSnapshot().controlsExpanded, false)
  reader.setControls(true)
  reader.dismiss({ target: root.querySelector('button') })
  assert.equal(reader.getSnapshot().controlsExpanded, true)
  reader.dismiss({ target: root.querySelector('p') })
  assert.equal(reader.getSnapshot().controlsExpanded, false)
  reader.dispose()
})

test('a late native fullscreen result is released after leaving the reader', async () => {
  const { reader, root, fullscreen, exits } = fixture()
  let ready
  root.requestFullscreen = () => new Promise(resolve => { ready = resolve })
  const entering = reader.enter()
  await reader.exit()
  fullscreen(root)
  ready()
  await entering
  assert.equal(reader.getSnapshot().active, false)
  assert.equal(exits(), 1)
  reader.dispose()
})

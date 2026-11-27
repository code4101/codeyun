import assert from 'node:assert/strict'
import test from 'node:test'
import { createRequire } from 'node:module'
import { observeSelectionToolbar, positionSelectionToolbar } from '../src/components/rich-text/selectionToolbar.ts'
import { selectionToolbarPosition } from '../src/components/rich-text/selectionToolbarPosition.ts'

const viewport = { left: 0, top: 0, right: 640, bottom: 480 }
const size = { width: 100, height: 32 }
const line = { left: 100, top: 120, right: 300, bottom: 144 }

test('selection toolbar stays immediately above the selection', () => {
  assert.deepEqual(selectionToolbarPosition([line], viewport, size), { left: 150, top: 80 })
})
test('screen edge flips toolbar below the selection and clamps horizontally', () => {
  assert.deepEqual(selectionToolbarPosition([{ left: 0, top: 4, right: 30, bottom: 28 }], viewport, size), { left: 8, top: 36 })
  assert.deepEqual(selectionToolbarPosition([{ ...line, left: 610, right: 640 }], viewport, size), { left: 532, top: 80 })
})
test('multi-column selection uses a visible focus line instead of a union midpoint', () => {
  const offscreen = { left: 700, right: 900, top: 50, bottom: 74 }
  assert.deepEqual(selectionToolbarPosition([line, offscreen], viewport, size), { left: 150, top: 80 })
  assert.equal(selectionToolbarPosition([offscreen], viewport, size), null)
  const second = { ...line, top: 150, bottom: 174 }
  assert.equal(selectionToolbarPosition([line, second], viewport, size)?.top, 110)
  assert.equal(selectionToolbarPosition([line, second], viewport, size, true)?.top, 80)
})
test('visual viewport offsets and dock clipping constrain placement', () => {
  assert.deepEqual(selectionToolbarPosition([line], { left: 120, top: 90, right: 320, bottom: 400 }, size), { left: 160, top: 152 })
})

test('native selectionchange drives the reader toolbar without mouseup or contextmenu', async t => {
  const { JSDOM } = createRequire(import.meta.url)('jsdom')
  const dom = new JSDOM('<section style="transform:translate(180px,40px);overflow:hidden"><article>selected words</article></section>')
  const win = dom.window
  const descriptor = Object.getOwnPropertyDescriptor(globalThis, 'Node')
  Object.defineProperty(globalThis, 'Node', { configurable: true, value: win.Node })
  t.after(() => {
    dom.window.close()
    if (descriptor) Object.defineProperty(globalThis, 'Node', descriptor)
    else Reflect.deleteProperty(globalThis, 'Node')
  })
  const doc = win.document
  const root = doc.querySelector('article')!
  const toolbar = doc.createElement('div')
  const selection = win.getSelection()!
  const range = doc.createRange()
  range.selectNodeContents(root)
  let rect = line
  range.getClientRects = () => [rect] as any
  toolbar.getBoundingClientRect = () => new win.DOMRect(0, 0, size.width, size.height) as DOMRect
  let refreshes = 0
  function position() {
    if (!toolbar.isConnected) return
    const point = positionSelectionToolbar(root, toolbar, true)
    if (point) Object.assign(toolbar.style, point)
    else toolbar.remove()
  }
  const observer = observeSelectionToolbar(doc, () => toolbar, () => {
    refreshes++
    if (selection.isCollapsed) toolbar.remove()
    else { doc.body.append(toolbar); position() }
  }, position)
  t.after(observer.dispose)
  selection.addRange(range)
  const settle = () => new Promise(resolve => setTimeout(resolve, 140))
  doc.dispatchEvent(new win.Event('selectionchange'))
  await settle()
  assert.equal(toolbar.parentElement, doc.body)
  assert.equal(toolbar.style.left, '150px')
  assert.equal(toolbar.style.top, '80px')
  rect = { ...line, top: 200, bottom: 224 }
  doc.dispatchEvent(new win.Event('selectionchange'))
  await settle()
  assert.equal(toolbar.style.top, '160px')
  doc.dispatchEvent(new win.Event('touchstart'))
  assert(observer.isTouchMouseEvent())
  selection.removeAllRanges()
  doc.dispatchEvent(new win.Event('selectionchange'))
  await settle()
  assert.equal(toolbar.isConnected, false)
  observer.dispose()
  const before = refreshes
  doc.dispatchEvent(new win.Event('selectionchange'))
  await settle()
  assert.equal(refreshes, before)
})

import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { fileURLToPath, pathToFileURL } from 'node:url'
import path from 'node:path'
import test from 'node:test'
import { build } from 'esbuild'
import { JSDOM } from 'jsdom'

const { window } = new JSDOM('<div id="root"></div>')
Object.assign(globalThis, { window, document: window.document, Node: window.Node, IS_REACT_ACT_ENVIRONMENT: true })
const { act, createElement } = await import('react')
const { createRoot } = await import('react-dom/client')
const resolvePackage = createRequire(import.meta.url).resolve
const frontend = fileURLToPath(new URL('../', import.meta.url))
const compiled = await build({
  entryPoints: [path.join(frontend, 'src/components/resource-explorer/ResourceExplorerView.tsx')],
  bundle: true, write: false, format: 'esm', platform: 'node', loader: { '.css': 'empty' },
  plugins: [{ name: 'external-react', setup(builder) {
    builder.onResolve({ filter: /^react$/ }, args => ({ path: pathToFileURL(resolvePackage(args.path)).href, external: true }))
  } }],
})
const { ResourceExplorerView } = await import(`data:text/javascript;base64,${Buffer.from(compiled.outputFiles[0].text).toString('base64')}`)

test('trusted drops target compressed folders or root; keyboard commands preserve selection', async () => {
  const file = { id: 'file', name: '图.prg', kind: 'file' }
  const locked = { id: 'locked', name: '共享.prg', kind: 'file' }
  const inner = { id: 'inner', name: '子目录', kind: 'directory', children: [] }
  const outer = { id: 'outer', name: '目录', kind: 'directory', children: [inner] }
  const second = { id: 'second', name: '第二张图.prg', kind: 'file' }
  const moves = []
  const commands = []
  const container = document.getElementById('root')
  const root = createRoot(container)
  const rows = () => container.querySelectorAll('[role=treeitem]')
  const transfer = { types: [], setData(type) { this.types.push(type) } }
  function dragEvent(element, type) {
    const event = new window.MouseEvent(type, { bubbles: true, cancelable: true })
    Object.defineProperty(event, 'dataTransfer', { value: transfer })
    act(() => element.dispatchEvent(event))
    return event
  }
  const click = (element, ctrlKey = false) => act(() => element.dispatchEvent(new window.MouseEvent('click', { bubbles: true, ctrlKey })))
  const key = (element, key, ctrlKey = false) => act(() => element.dispatchEvent(new window.KeyboardEvent('keydown', { bubbles: true, cancelable: true, key, ctrlKey })))

  await act(async () => root.render(createElement(ResourceExplorerView, {
    nodes: [file, locked, outer, second], multiSelect: true, canDrag: n => ['file', 'second', 'inner'].includes(n.id),
    canDrop: (source, target) => target === null || target.id === 'inner',
    onMove: (sources, target) => moves.push([sources.map(source => source.id).join(','), target?.id ?? 'root']),
    onCommand: (command, selection, target) => commands.push([command, selection.map(n => n.id), target?.id ?? 'root']),
  })))
  try {
    dragEvent(rows()[2], 'drop')
    assert.equal(moves.length, 0)
    assert.equal(dragEvent(rows()[1], 'dragstart').defaultPrevented, true)
    dragEvent(rows()[0], 'dragstart')
    assert.deepEqual(transfer.types, ['application/x-codeyun-resource'])
    assert.equal(dragEvent(rows()[1], 'dragover').defaultPrevented, true, 'file rows accept a drop into their parent')
    assert.equal(dragEvent(rows()[2], 'dragover').defaultPrevented, true)
    assert.equal(transfer.dropEffect, 'move')
    assert.ok(rows()[2].classList.contains('drop-target'))
    dragEvent(rows()[2], 'drop')
    assert.deepEqual(moves, [['file', 'inner']])

    dragEvent(rows()[0], 'dragstart')
    const rootDrop = container.querySelector('.root-drop')
    dragEvent(rootDrop, 'dragover')
    dragEvent(rootDrop, 'drop')
    assert.deepEqual(moves, [['file', 'inner'], ['file', 'root']])
    dragEvent(rows()[0], 'dragstart')
    dragEvent(rows()[0], 'dragend')
    dragEvent(rows()[2], 'drop')
    assert.equal(moves.length, 2, 'cancelled drags cannot move a resource')

    click(rows()[0])
    click(rows()[3], true)
    dragEvent(rows()[0], 'dragstart')
    dragEvent(rows()[2], 'drop')
    assert.deepEqual(moves[2], ['file,second', 'inner'])
    key(rows()[3], 'x', true)
    assert.deepEqual(commands.at(-1), ['cut', ['file', 'second'], 'root'])
    key(rows()[3], 'v', true)
    assert.deepEqual(commands.at(-1), ['paste', ['file', 'second'], 'root'])
    click(rows()[2])
    dragEvent(rows()[2], 'dragstart')
    dragEvent(container.querySelector('[role=tree]'), 'drop')
    assert.deepEqual(moves.at(-1), ['inner', 'root'])
    click(rows()[0])
    key(rows()[0], 'F2')
    assert.deepEqual(commands.at(-1), ['rename', ['file'], 'root'])
    key(rows()[0], 'Delete')
    assert.deepEqual(commands.at(-1), ['delete', ['file'], 'root'])
  } finally {
    act(() => root.unmount())
  }
})

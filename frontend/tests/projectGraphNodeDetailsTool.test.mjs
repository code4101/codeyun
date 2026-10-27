import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import test from 'node:test'
import { build } from 'esbuild'
import { parse, compileScript } from '@vue/compiler-sfc'
import { JSDOM } from 'jsdom'

const dom = new JSDOM('<body><div id="app"></div></body>', { url: 'http://localhost/' })
for (const key of ['window', 'document', 'Element', 'HTMLElement', 'SVGElement', 'Node']) globalThis[key] = dom.window[key]
const { createApp, h, ref, nextTick } = await import('vue')
const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
// The linked panel mock reports capabilities asynchronously, like a real document load.
const mocks = {
  plate: `export default {setup(_p,{expose}){expose({flush:async()=>{}});return()=>null}}`,
  linked: `import {ref,watch} from 'vue'; export const control={role:'editor'}; export default {props:['documentId','reading'],emits:['loaded','detach'],setup(p,{expose,emit}){
    const canEdit=ref(false), note=ref(null)
    watch(()=>p.documentId,id=>{canEdit.value=false;note.value=null;if(!id)return;setTimeout(()=>{note.value={id,created_at:1,updated_at:2};canEdit.value=control.role==='editor';emit('loaded',note.value)},20)},{immediate:true})
    expose({flush:async()=>true,canEdit,note});return()=>null}}`,
  element: `export const ElMessageBox={prompt:async()=>({value:''})}`,
}
const compiled = await build({
  stdin: { contents: `export {default as Tool} from './src/plugins/modules/project-graph/NodeDetailsTool.vue'; export {control} from 'linked-mock';`, resolveDir: frontend },
  bundle: true, write: false, format: 'esm', platform: 'node',
  plugins: [{ name: 'details-test', setup(builder) {
    builder.onResolve({ filter: /^vue$/ }, () => ({ path: pathToFileURL(path.join(frontend, 'node_modules/vue/index.mjs')).href, external: true }))
    builder.onResolve({ filter: /PlateEditor\.vue$/ }, () => ({ namespace: 'mock', path: 'plate' }))
    builder.onResolve({ filter: /(LinkedDocumentPanel\.vue|^linked-mock)$/ }, () => ({ namespace: 'mock', path: 'linked' }))
    builder.onResolve({ filter: /^element-plus$/ }, () => ({ namespace: 'mock', path: 'element' }))
    builder.onResolve({ filter: /^@\// }, args => ({ path: path.join(frontend, 'src', args.path.slice(2)) + (path.extname(args.path) ? '' : '.ts') }))
    builder.onLoad({ filter: /.*/, namespace: 'mock' }, args => ({ contents: mocks[args.path], resolveDir: frontend, loader: 'ts' }))
    builder.onLoad({ filter: /\.vue$/ }, async ({ path: filename }) => {
      const { descriptor } = parse(await readFile(filename, 'utf8'), { filename })
      return { contents: compileScript(descriptor, { id: filename, inlineTemplate: true }).content, loader: 'ts' }
    })
  } }],
})
const { Tool, control } = await import(`data:text/javascript;base64,${Buffer.from(compiled.outputFiles[0].text).toString('base64')}`)
const wait = ms => new Promise(resolve => setTimeout(resolve, ms))
const reference = id => [{ type: 'codeyun-document-ref', resource: 'note', id, children: [{ text: '' }] }]

function mountTool() {
  const node = ref({ id: 'n1', title: 'N', value: [] }), tool = ref(), requests = []
  const app = createApp({ setup: () => () => h(Tool, { ref: tool, node: node.value, onDocument: (...args) => requests.push(args) }) })
  app.mount('#app')
  return { app, node, tool, requests }
}

for (const [role, expected] of [['editor', true], ['viewer', false]]) {
  test(`creating a blank body opens the same node's new document ${expected ? 'in edit mode' : 'read-only for a viewer'}`, async () => {
    control.role = role
    const { app, node, tool, requests } = mountTool()
    await nextTick()
    assert.equal(tool.value.canEdit, true, 'a blank node can start its document')
    await tool.value.toggleMode()
    assert.deepEqual(requests, [['n1', 'create', undefined]], 'first edit creates an independent document, not an inline body')
    // The ordinary editor reopens: a transient empty selection, then the same node with its reference.
    node.value = null; await nextTick()
    node.value = { id: 'n1', title: 'N', value: reference('42') }; await nextTick()
    await wait(60); await nextTick()
    assert.equal(tool.value.editing, expected)
    assert.equal(tool.value.times.updatedAt, 2, 'header times come from the document, not the node')
    app.unmount()
  })
}

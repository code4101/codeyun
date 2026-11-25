import assert from 'node:assert/strict'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import test from 'node:test'
import { build } from 'esbuild'
import { JSDOM } from 'jsdom'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'

const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const out = await build({
  entryPoints: [path.join(frontend, 'src/plugins/modules/project-graph/DocumentGraphLinks.tsx')],
  jsx: 'automatic', bundle: true, write: false, format: 'esm', platform: 'node',
})
const { DocumentGraphLinks } = await import(`data:text/javascript;base64,${Buffer.from(out.outputFiles[0].text).toString('base64')}`)
const graphs = [{ id: '11', title: '整体规划' }, { id: '22', title: '协同' }]
const render = props => new JSDOM(renderToStaticMarkup(createElement(DocumentGraphLinks, props))).window.document

test('lists every referencing graph as a link', () => {
  const document = render({ graphs, href: id => `/notes/project-graph?doc=${id}` })
  const links = [...document.querySelectorAll('a')].map(a => [a.textContent, a.getAttribute('href')])
  assert.deepEqual(links, [['整体规划', '/notes/project-graph?doc=11'], ['协同', '/notes/project-graph?doc=22']])
})

test('a link builder that throws (unknown route) never breaks the list', () => {
  const document = render({ graphs, href: () => { throw new Error('No match for {"name":"ProjectGraph"}') } })
  assert.deepEqual([...document.querySelectorAll('a')].map(a => a.getAttribute('href')), ['/notes/project-graph?doc=11', '/notes/project-graph?doc=22'])
})

test('no referencing graph renders nothing', () => {
  const document = render({ graphs: [] })
  assert.equal(document.querySelector('.share-graphs'), null)
})

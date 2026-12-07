import assert from 'node:assert/strict'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import test from 'node:test'
import { build } from 'esbuild'
import { JSDOM } from 'jsdom'

const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const out = await build({
  entryPoints: [path.join(frontend, 'src/router/defaultLinkTargets.ts')],
  bundle: true, write: false, format: 'esm', platform: 'node',
})
const { applyDefaultLinkTarget, installDefaultLinkTargets, shouldOpenLinkInNewWindow } =
  await import(`data:text/javascript;base64,${Buffer.from(out.outputFiles[0].text).toString('base64')}`)

function fixture(html) {
  const dom = new JSDOM(`<!doctype html><body>${html}</body>`, { url: 'https://code4101.com/current' })
  return { dom, document: dom.window.document }
}

test('all ordinary links use a new window while special links keep their behavior', () => {
  const { document } = fixture(`
    <a id="relative" href="/tools/reset-codex">relative</a>
    <a id="external" href="https://example.com/">external</a>
    <a id="fragment" href="#section">fragment</a>
    <a id="self" href="/same" target="_self">self</a>
    <a id="download" href="/file.csv" download>download</a>
    <a id="mail" href="mailto:test@example.com">mail</a>
  `)
  for (const anchor of document.querySelectorAll('a')) applyDefaultLinkTarget(anchor)
  assert.equal(document.querySelector('#relative').target, '_blank')
  assert.equal(document.querySelector('#external').target, '_blank')
  assert.match(document.querySelector('#relative').rel, /(?:^|\s)noopener(?:\s|$)/)
  assert.equal(document.querySelector('#fragment').target, '')
  assert.equal(document.querySelector('#self').target, '_self')
  assert.equal(document.querySelector('#download').target, '')
  assert.equal(document.querySelector('#mail').target, '')
})

test('dynamically inserted links receive the target and clicks do not reach SPA handlers', async () => {
  const { dom, document } = fixture('')
  const uninstall = installDefaultLinkTargets(document)
  const anchor = document.createElement('a')
  anchor.href = '/tools/reset-codex'
  let bubbled = false
  anchor.addEventListener('click', () => { bubbled = true })
  document.body.append(anchor)
  await new Promise(resolve => setTimeout(resolve, 0))
  assert.equal(anchor.target, '_blank')
  assert.equal(shouldOpenLinkInNewWindow(anchor), true)

  document.addEventListener('click', event => event.preventDefault(), true)
  anchor.dispatchEvent(new dom.window.MouseEvent('click', { bubbles: true, cancelable: true, button: 0 }))
  assert.equal(bubbled, false)
  uninstall()
  dom.window.close()
})

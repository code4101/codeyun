import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import test from 'node:test'
import { stripPendingEditorImages } from '../src/components/rich-text/htmlNoteContent.ts'

const require = createRequire(import.meta.url)
const { JSDOM } = require('jsdom')
const dom = new JSDOM('<!doctype html>')
;(globalThis as any).DOMParser = dom.window.DOMParser

test('pending local image previews never reach persisted HTML', () => {
  const pending = 'blob:http://localhost/preview-image'
  const stored = '/static/attachments/image.png'
  const html = `<p>前文</p><p><img src="${pending}" alt="截图"></p><p><img src="${stored}" alt="已上传"></p><p>后文</p>`

  const result = stripPendingEditorImages(html, new Set([pending]))

  assert.equal(result.includes(pending), false)
  assert.equal(result.includes(stored), true)
  assert.equal(result.includes('前文'), true)
  assert.equal(result.includes('后文'), true)
})

test('published HTML stays byte-identical when no preview is pending', () => {
  const html = '<p>正文</p><p><img src="/static/attachments/image.png"></p>'
  assert.equal(stripPendingEditorImages(html, new Set()), html)
})

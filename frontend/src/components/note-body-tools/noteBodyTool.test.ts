import assert from 'node:assert/strict'
import { test } from 'node:test'
import { detectNoteBodyTool } from './noteBodyTool.ts'

test('a standalone URL or linked label uses the article tool', () => {
  assert.deepEqual(detectNoteBodyTool('html', '<p>https://example.com/post</p>'), {
    kind: 'link',
    url: 'https://example.com/post',
  })
  assert.deepEqual(detectNoteBodyTool('html', '<a href="https://example.com/post">文章标题</a>'), {
    kind: 'link',
    url: 'https://example.com/post',
  })
  assert.deepEqual(detectNoteBodyTool('markdown', '[文章标题](https://example.com/post)'), {
    kind: 'link',
    url: 'https://example.com/post',
  })
})

test('a URL inside authored content stays in the document tool', () => {
  assert.deepEqual(detectNoteBodyTool('html', '<p>参考 <a href="https://example.com/post">原文</a></p>'), {
    kind: 'document',
    format: 'html',
  })
  assert.deepEqual(detectNoteBodyTool('markdown', '参考 https://example.com/post'), {
    kind: 'document',
    format: 'markdown',
  })
  assert.deepEqual(detectNoteBodyTool('markdown', 'https://a.example https://b.example'), {
    kind: 'document',
    format: 'markdown',
  })
})

test('weekly issue notes open a source link and authored excerpts remain documents', () => {
  const url = 'https://github.com/ruanyf/weekly/blob/master/docs/issue-420.md'
  const link = `<p><a href="${url}" target="_blank" rel="noopener noreferrer">${url}</a></p>`
  assert.deepEqual(detectNoteBodyTool('html', link), { kind: 'source-link', url })
  assert.deepEqual(detectNoteBodyTool('html', `${link}<p>我的手动摘抄</p>`), { kind: 'document', format: 'html' })
})

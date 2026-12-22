import assert from 'node:assert/strict'
import { test } from 'node:test'
import { cueSeparator } from '../src/standard/video/video-study/transcriptText.ts'

test('keeps CJK cues adjacent and separates Latin word boundaries only', () => {
  assert.equal(cueSeparator('它已经动手干活。', '还快还能指挥它'), '')
  assert.equal(cueSeparator('Hello', 'world'), ' ')
  assert.equal(cueSeparator('Done.', 'Next'), ' ')
  assert.equal(cueSeparator('中文。', 'AI'), '')
  assert.equal(cueSeparator('OpenAI', '谷歌'), '')
})

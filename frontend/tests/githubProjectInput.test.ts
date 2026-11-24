import assert from 'node:assert/strict'
import test from 'node:test'
import { githubProjectHref, parseProjectInput } from '../src/standard/development/github-projects/projectInput.ts'

test('project registration accepts the compact form and GitHub repository metadata', () => {
  const compact = parseProjectInput(' 456  owner/demo ')
  assert.equal(compact?.github_repo_id, 456)
  assert.equal(compact?.html_url, 'https://github.com/owner/demo')
  assert.equal(compact?.source?.source_label, '手工录入')
  const pasted = parseProjectInput(JSON.stringify({
    id: 123, full_name: ' owner/demo ', stargazers_count: 345, license: { spdx_id: 'MIT' },
    topics: ['docs', null, ''], private: true, pushed_at: '2026-11-23T00:00:00Z',
  }))
  assert.equal(pasted?.github_repo_id, 123)
  assert.equal(pasted?.license_spdx_id, 'MIT')
  assert.equal(pasted?.stars, 345)
  assert.equal(pasted?.private, true)
  assert.deepEqual(pasted?.topics, ['docs'])
  assert.equal(pasted?.pushed_at, '2026-11-23T00:00:00Z')
})

test('invalid identities do not submit and older links retain safe defaults', () => {
  for (const text of ['', '0 owner/demo', '{"id":1,"full_name":"a/b/c"}', '9007199254740993 a/b', '{']) {
    assert.equal(parseProjectInput(text), null, text)
  }
  assert.equal(githubProjectHref('owner/demo', 'javascript:alert(1)'), 'https://github.com/owner/demo')
  assert.equal(githubProjectHref('owner/demo', 'https://git.example/owner/demo'), 'https://git.example/owner/demo')
  assert.equal(githubProjectHref('invalid', 'file:///tmp/item'), undefined)
})

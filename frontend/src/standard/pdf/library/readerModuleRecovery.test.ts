import assert from 'node:assert/strict'
import test from 'node:test'
import { isReaderModuleLoadError, recoverReaderModuleLoad } from './readerModuleRecovery.ts'

const failure = new Error('Failed to fetch dynamically imported module: https://example.test/assets/EbookView-old.js')
function fixture() {
  const values = new Map<string, string>()
  let reloads = 0
  const browser = {
    sessionStorage: {
      getItem: (key: string) => values.get(key) ?? null,
      setItem: (key: string, value: string) => { values.set(key, value) },
    },
    location: { reload: () => { reloads++ } },
  }
  return { browser, values, reloads: () => reloads }
}

test('module transport errors are distinguished from book and API errors', () => {
  assert.equal(isReaderModuleLoadError(failure), true)
  assert.equal(isReaderModuleLoadError(new Error('Importing a module script failed.')), true)
  assert.equal(isReaderModuleLoadError(new Error('Unable to preload CSS for /assets/book.css')), true)
  assert.equal(isReaderModuleLoadError(new Error('Failed to fetch')), false)
  assert.equal(isReaderModuleLoadError(new Error('请求超过 30 秒仍未完成')), false)
})

test('refresh resets the module cache once, and the guard survives a new caller', () => {
  const f = fixture()
  assert.equal(recoverReaderModuleLoad(failure, f.browser), true)
  assert.equal(recoverReaderModuleLoad(failure, { ...f.browser }), false)
  assert.equal(f.reloads(), 1)
})

test('an older failure does not permanently disable recovery', () => {
  const f = fixture()
  f.values.set('codeyun:reader-module-reload', String(Date.now() - 6 * 60 * 1000))
  assert.equal(recoverReaderModuleLoad(failure, f.browser), true)
})

test('ordinary book errors and disabled storage keep manual recovery', () => {
  const f = fixture()
  assert.equal(recoverReaderModuleLoad(new Error('无权读取'), f.browser), false)
  f.browser.sessionStorage.setItem = () => { throw new Error('storage denied') }
  assert.equal(recoverReaderModuleLoad(failure, f.browser), false)
  assert.equal(f.reloads(), 0)
})

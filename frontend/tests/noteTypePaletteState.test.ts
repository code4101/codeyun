import assert from 'node:assert/strict'
import test from 'node:test'
import type { AxiosResponse } from 'axios'
import api from '../src/api/index'
import { ensureNoteTypePaletteLoaded, getOrderedNodeTypes } from '../src/features/notes/nodeConfig'
import { getNoteTypePaletteState, resetNoteTypePaletteState, subscribeNoteTypePalette } from '../src/features/notes/noteTypePaletteState'

function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>(done => { resolve = done })
  return { promise, resolve }
}

test('a slow palette response after reset cannot replace the next account palette', async () => {
  const prior = api.defaults.adapter
  const storage = Object.getOwnPropertyDescriptor(globalThis, 'localStorage')
  Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: { getItem: () => null } })
  const sent = deferred<void>()
  const first = deferred<AxiosResponse>()
  const updates: string[][] = []
  let requests = 0
  const unsubscribe = subscribeNoteTypePalette(() => updates.push(Object.keys(getNoteTypePaletteState().items)))
  api.defaults.adapter = async config => {
    if (++requests === 1) {
      sent.resolve()
      return first.promise
    }
    return {
      config, status: 200, statusText: 'OK', headers: {},
      data: { items: [{ key: 'custom_next', label: '下一账号', order: 10, color: '#204060', source: 'custom', builtin: false }] },
    }
  }
  try {
    resetNoteTypePaletteState()
    const old = ensureNoteTypePaletteLoaded(true)
    await sent.promise
    resetNoteTypePaletteState()
    await ensureNoteTypePaletteLoaded(true)
    first.resolve({
      status: 200, statusText: 'OK', headers: {}, config: { headers: {} } as AxiosResponse['config'],
      data: { items: [{ key: 'custom_old', label: '上一账号', order: 10, color: '#102030', source: 'custom', builtin: false }] },
    })
    await old
    assert.ok(getOrderedNodeTypes().some(item => item.id === 'custom_next'))
    assert.ok(updates.every(keys => !keys.includes('custom_old')))
    assert.equal(requests, 2)
  } finally {
    api.defaults.adapter = prior
    if (storage) Object.defineProperty(globalThis, 'localStorage', storage)
    else Reflect.deleteProperty(globalThis, 'localStorage')
    unsubscribe()
    resetNoteTypePaletteState()
  }
})

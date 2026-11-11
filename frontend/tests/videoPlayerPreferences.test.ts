import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createVideoPlayerPreferences } from '../src/standard/tools/video-study/videoPlayerPreferences.ts'

function memoryStorage(): Storage {
 const values = new Map<string, string>()
 return { get length() { return values.size }, key: i => [...values.keys()][i] ?? null,
  getItem: k => values.get(k) ?? null, setItem: (k, v) => { values.set(k, String(v)) },
  removeItem: k => { values.delete(k) }, clear: () => values.clear() }
}

test('restores account preferences and SDK settings without importing another user or global defaults', () => {
 const storage = memoryStorage()
 storage.setItem('dplayer-volume', '.9')
 const a = createVideoPlayerPreferences('a', storage), b = createVideoPlayerPreferences('b', storage)
 a.update({ quality: 80, source: 'local', playbackRate: 1.5, muted: true, loop: true })
 a.sdkStorage.setItem('dplayer-volume', '.2')
 a.sdkStorage.setItem('dplayer-danmaku-show', '0')
 const restored = createVideoPlayerPreferences('a', storage)
 assert.equal(restored.read().quality, 80)
 assert.equal(restored.read().playbackRate, 1.5)
 assert.equal(restored.read().source, 'local')
 assert.equal(restored.sdkStorage.getItem('dplayer-danmaku-show'), '0')
 assert.equal(restored.sdkStorage.getItem('dplayer-volume'), '.2')
 assert.equal(b.read().quality, 64)
 assert.equal(b.read().muted, false)
 assert.equal(b.sdkStorage.getItem('dplayer-volume'), null)
 assert.equal(storage.getItem('dplayer-volume'), '.9')
 b.sdkStorage.setItem('dplayer-volume', '.4')
 a.sdkStorage.clear()
 assert.equal(b.sdkStorage.getItem('dplayer-volume'), '.4')
 assert.equal(a.read().quality, 80)
})

test('merges writes from separate videos and rejects corrupt preferences', () => {
 const storage = memoryStorage(), first = createVideoPlayerPreferences('a', storage), second = createVideoPlayerPreferences('a', storage)
 first.update({ quality: 80 }); second.update({ playbackRate: 2 })
 assert.equal(first.read().quality, 80)
 assert.equal(first.read().playbackRate, 2)
 storage.setItem('codeyun.video-study.player:a:settings', '{invalid')
 assert.equal(first.read().quality, 64)
 first.update({ quality: -1, playbackRate: NaN })
 assert.equal(first.read().playbackRate, 1)
 first.sdkStorage.setItem('dplayer-volume', 'invalid')
 assert.equal(first.sdkStorage.getItem('dplayer-volume'), null)
})

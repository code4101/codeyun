import assert from 'node:assert/strict'
import test from 'node:test'
import { createVideoPlaybackPositions, videoDurationScale } from '../src/standard/video/video-study/videoTimeline.ts'

test('duration and bookmark use the same whole-hour scale', () => {
  const short = videoDurationScale(16 * 60, 8 * 60)
  assert.equal(short?.hours, 1)
  assert.equal(short?.fill, 100 * 16 / 60)
  assert.equal(short?.bookmarkOffset, 100 * 8 / 60)
  assert.equal(videoDurationScale(3600)?.hours, 1)
  const long = videoDurationScale(90 * 60, 30 * 60)
  assert.equal(long?.hours, 2)
  assert.equal(long?.fill, 75)
  assert.equal(long?.bookmarkOffset, 25)
  assert.equal(videoDurationScale(7201, 7202)?.bookmark, 7201)
  assert.equal(videoDurationScale(0), undefined)
  assert.equal(videoDurationScale(3600, 0)?.bookmarkOffset, undefined)
})

test('bookmarks survive a new reader and are isolated by account and video', () => {
  const values = new Map<string, string>()
  const storage: Storage = {
    get length() { return values.size },
    key: index => [...values.keys()][index] ?? null,
    getItem: key => values.get(key) ?? null,
    setItem: (key, value) => { values.set(key, value) },
    removeItem: key => { values.delete(key) },
    clear: () => values.clear(),
  }
  const alice = createVideoPlaybackPositions('alice', storage)
  const bob = createVideoPlaybackPositions('bob', storage)
  alice.save('video-1', 25)
  alice.save('video-2', 31)
  bob.save('video-1', 70)
  alice.save('video-1', 0)
  assert.deepEqual({ ...createVideoPlaybackPositions('alice', storage).readAll() }, { 'video-1': 25, 'video-2': 31 })
  assert.deepEqual({ ...bob.readAll() }, { 'video-1': 70 })
})

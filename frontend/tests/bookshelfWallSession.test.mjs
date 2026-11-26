import assert from 'node:assert/strict'
import test from 'node:test'
import { createBookshelfWallSession } from '../src/standard/library/library/bookshelfWallSession.ts'

const position = { shelfIndex: 2, xRatio: .4, yRatio: .6 }
const wallKey = 'codeyun.pdf-library.wall-sites.66.own'
const canvasKey = 'codeyun.pdf-library.bookshelf.canvas.v2.66.own'

function fixture(entries) {
  const records = new Map(entries)
  const context = { owner: 66, shelf: 'own', generation: 1, owned: true, active: true }
  const storage = { getItem: key => records.get(key) ?? null, setItem: (key, value) => records.set(key, value) }
  const session = createBookshelfWallSession({ context: () => context, storage: () => storage, siteIds: () => ['reference'] })
  session.sync()
  return { context, records, session }
}

test('legacy conversion preserves entries whose websites are not currently rendered', () => {
  const { records, session } = fixture([[wallKey, JSON.stringify({
    reference: { x: 220, y: 60 }, missing: { x: 50, y: 20 },
  })]])
  const { scope } = session.getSnapshot()
  session.migrate(scope, { reference: position, missing: position })
  assert.deepEqual(JSON.parse(records.get(wallKey)), { reference: position, missing: { x: 50, y: 20 } })
  assert.deepEqual(session.getSnapshot().legacyPositions, { missing: { x: 50, y: 20 } })
})

test('a captured wall edit is rejected after a shelf change, sharing or account replacement', () => {
  const { context, records, session } = fixture()
  const { scope } = session.getSnapshot()
  context.shelf = 'other'
  assert.equal(session.commit(scope, { reference: position }), false)
  session.sync()
  context.shelf = 'own'
  session.sync()
  assert.equal(session.commit(scope, { reference: position }), false)
  const current = session.getSnapshot().scope
  context.owned = false
  assert.equal(session.commit(current, { reference: position }), false)
  context.owned = true
  context.generation += 1
  assert.equal(session.commit(current, { reference: position }), false)
  context.owner = 67
  session.sync()
  assert.equal(session.commit(session.getSnapshot().scope, { reference: position }), true)
  assert.equal(records.has(wallKey), false)
  assert.deepEqual(JSON.parse(records.get('codeyun.pdf-library.wall-sites.67.own')), { reference: position })
})

test('canvas growth rescales once using the committed width and retains the existing storage format', () => {
  const { records, session } = fixture([[wallKey, JSON.stringify({ reference: position })]])
  const { scope } = session.getSnapshot()
  assert.equal(session.expand(scope, 1200, 600), true)
  const { expansion } = session.getSnapshot()
  assert.deepEqual(JSON.parse(records.get(canvasKey)), { minWidth: 1200 })
  session.finishExpansion(scope, expansion, 1200)
  assert.deepEqual(JSON.parse(records.get(wallKey)), { reference: { ...position, xRatio: .2 } })
  session.finishExpansion(scope, expansion, 1200)
  assert.equal(session.getSnapshot().positions.reference.xRatio, .2)
})

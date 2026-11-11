import assert from 'node:assert/strict'
import test from 'node:test'
import { paperAppearance } from '../src/research/components/paper/paperAppearance.ts'
const contrast = (color: string) => {
  const rgb = color.match(/\d+/g)!.map(Number).map(v => { const s = v / 255; return s <= .04045 ? s / 12.92 : ((s + .055) / 1.055) ** 2.4 })
  return 1.05 / (.2126 * rgb[0]! + .7152 * rgb[1]! + .0722 * rgb[2]! + .05)
}
test('same evidence gives the same group; workshops and unknown venues do not become top conferences', () => {
  assert.equal(paperAppearance(null, 'ICLR 2024 poster', 2024).group, 'top')
  assert.equal(paperAppearance({ award: 'Best Paper', venue: { name: 'ICLR' } }).group, 'award')
  assert.equal(paperAppearance(null, { name: 'ICLR Workshop', workshop: true }).group, 'other')
  assert.equal(paperAppearance(null, 'ordinary venue').group, 'other')
  assert.equal(paperAppearance().group, 'unknown')
  assert.equal(paperAppearance({ venue: { name: 'NeurIPS' } }).group, 'top')
  assert.equal(paperAppearance({ venue: { name: 'ICLR 2024 oral' } }, 'arXiv preprint', 2023).group, 'top')
})
test('age affects only shade; every shade remains at least 4.5:1 on white', () => {
  for (const [metrics, venue] of [[{award: 'Best Paper'}, 'ICLR'], [null, 'ICLR'], [null, 'Other venue'], [null, null]] as const) {
    const recent = paperAppearance(metrics, venue, 2026, 2026)
    for (let age = 0; age <= 30; age++) {
      const old = paperAppearance(metrics, venue, 2026 - age, 2026)
      assert.equal(old.group, recent.group)
      assert.ok(contrast(old.color) >= 4.5, old.color)
      assert.ok(contrast(old.color) <= contrast(recent.color))
    }
    assert.notEqual(recent.color, paperAppearance(metrics, venue, 2010, 2026).color)
    assert.equal(paperAppearance(metrics, venue, null, 2026).year, null)
    assert.equal(paperAppearance(metrics, venue, 2030, 2026).color, recent.color)
  }
})

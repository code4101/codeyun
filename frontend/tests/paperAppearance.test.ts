import assert from 'node:assert/strict'
import test from 'node:test'
import { paperAppearance, venueRank } from '../src/research/components/paper/paperAppearance.ts'
const contrast = (color: string) => {
  const rgb = color.match(/\d+/g)!.map(Number).map(v => { const s = v / 255; return s <= .04045 ? s / 12.92 : ((s + .055) / 1.055) ** 2.4 })
  return 1.05 / (.2126 * rgb[0]! + .7152 * rgb[1]! + .0722 * rgb[2]! + .05)
}
test('venues use the CCF A/B/C groups and non-main tracks stay neutral', () => {
  assert.equal(venueRank({ name: 'ICLR 2024 poster' }), 'a')
  assert.equal(venueRank({ name: 'NeurIPS 2025 Datasets and Benchmarks' }), 'a')
  assert.equal(venueRank({ name: 'ACL (1) 2024' }), 'a')
  assert.equal(venueRank({ name: 'EMNLP 2025' }), 'b')
  assert.equal(venueRank({ name: 'IJCAI 2026' }), 'b')
  assert.equal(venueRank({ name: 'AISTATS 2025' }), 'c')
  assert.equal(venueRank({ name: 'TPAMI' }), 'a')
  assert.equal(venueRank({ name: 'TACL' }), 'b')
  assert.equal(venueRank({ name: 'Expert Systems with Applications' }), 'c')
  assert.equal(venueRank({ name: 'COLM 2026' }), 'unknown')
  assert.equal(venueRank({ name: 'TMLR' }), 'unknown')
  assert.equal(venueRank({ name: 'Findings of ACL 2025' }), 'unknown')
  assert.equal(venueRank({ name: 'ICLR Workshop', workshop: true }), 'unknown')
  assert.equal(venueRank({ name: 'https://www.anthropic.com/news/example' }), 'unknown')
  assert.equal(venueRank({ name: 'xlang.ai' }), 'unknown')
  assert.equal(venueRank({ name: 'Z.ai Technical Blog' }), 'unknown')
  assert.equal(venueRank(), 'unknown')
})
test('paper colour follows the venue, not awards or the year', () => {
  assert.equal(paperAppearance({ venue: { name: 'ICLR' } }).group, 'a')
  assert.equal(paperAppearance({ venue: { name: 'ICLR' }, award: 'Best Paper' } as never).group, 'a')
  assert.equal(paperAppearance(null, 'EMNLP 2025', 2025).group, 'b')
  assert.equal(paperAppearance(null, 'AISTATS 2025', 2025).group, 'c')
  assert.equal(paperAppearance(null, 'ordinary venue', 2025).group, 'unknown')
  assert.equal(paperAppearance().group, 'unknown')
})
test('age affects only shade; every shade remains at least 4.5:1 on white', () => {
  for (const venue of ['ICLR', 'EMNLP', 'AISTATS', 'Other venue', null]) {
    const recent = paperAppearance(null, venue, 2026, 2026)
    for (let age = 0; age <= 30; age++) {
      const old = paperAppearance(null, venue, 2026 - age, 2026)
      assert.equal(old.group, recent.group)
      assert.ok(contrast(old.color) >= 4.5, old.color)
      assert.ok(contrast(old.color) <= contrast(recent.color))
    }
    assert.notEqual(recent.color, paperAppearance(null, venue, 2010, 2026).color)
    assert.equal(paperAppearance(null, venue, null, 2026).year, null)
    assert.equal(paperAppearance(null, venue, 2030, 2026).color, recent.color)
  }
})

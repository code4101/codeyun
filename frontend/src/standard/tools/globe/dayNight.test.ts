import { test } from 'node:test'
import assert from 'node:assert/strict'
import { nightShading, subsolarPoint, terminatorLatitude } from './dayNight.ts'

test('subsolar point follows the seasons and Earth rotation', () => {
  const juneNoon = subsolarPoint(new Date('2026-06-21T12:00:00Z'))
  assert.ok(Math.abs(juneNoon.latitude - 23.4) < 1, String(juneNoon.latitude))
  assert.ok(Math.abs(juneNoon.longitude) < 5, String(juneNoon.longitude))

  const decemberNoon = subsolarPoint(new Date('2026-12-23T12:00:00Z'))
  assert.ok(Math.abs(decemberNoon.latitude + 23.4) < 1, String(decemberNoon.latitude))

  const beijingNoon = subsolarPoint(new Date('2026-12-23T04:00:00Z'))
  assert.ok(Math.abs(beijingNoon.longitude - 120) < 5, String(beijingNoon.longitude))
})

test('terminator places polar night correctly in both hemispheres', () => {
  const northernWinter = subsolarPoint(new Date('2026-12-23T12:00:00Z'))
  assert.ok(Math.abs(terminatorLatitude(0, northernWinter) - 66.5) < 1.5, String(terminatorLatitude(0, northernWinter)))
  assert.ok(Math.abs(terminatorLatitude(180, northernWinter) + 66.5) < 1.5, String(terminatorLatitude(180, northernWinter)))

  const northernSummer = subsolarPoint(new Date('2026-06-21T12:00:00Z'))
  assert.ok(Math.abs(terminatorLatitude(0, northernSummer) + 66.5) < 1.5, String(terminatorLatitude(0, northernSummer)))
  assert.ok(Math.abs(terminatorLatitude(180, northernSummer) - 66.5) < 1.5, String(terminatorLatitude(180, northernSummer)))
})

test('night shading polygon encloses the dark pole across the whole longitude range', () => {
  const december = nightShading(new Date('2026-12-23T12:00:00Z'))
  const decemberRing = december.features[0]!.geometry.coordinates[0]!
  assert.ok(decemberRing.some(([, lat]) => lat === 90), 'north pole edge is covered in northern winter')
  assert.ok(!decemberRing.some(([, lat]) => lat === -90), 'south pole stays outside the night polygon')
  assert.equal(decemberRing[0]![0], -180)
  assert.equal(decemberRing[0]![1], decemberRing[decemberRing.length - 1]![1])

  const june = nightShading(new Date('2026-06-21T12:00:00Z'))
  const juneRing = june.features[0]!.geometry.coordinates[0]!
  assert.ok(juneRing.some(([, lat]) => lat === -90), 'south pole edge is covered in southern winter')
  assert.ok(!juneRing.some(([, lat]) => lat === 90), 'north pole stays outside the night polygon')
})

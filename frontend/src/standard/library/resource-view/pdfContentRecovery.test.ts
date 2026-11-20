import assert from 'node:assert/strict'
import test from 'node:test'
import { createPdfContentRecovery, isPdfContentRequestError } from './pdfContentRecovery.ts'

test('renew a fifteen-minute content URL before a late page needs another range', () => {
  let time = 0
  const lease = createPdfContentRecovery(() => time)
  lease.renewed(900)
  assert.equal(lease.delay(), 840000)
  time = 839999
  assert.equal(lease.due(), false)
  time = 840000
  assert.equal(lease.due(), true)
  lease.renewed(900)
  assert.equal(lease.due(), false)
  time += 20 * 60000 // a suspended/background tab must check again on return
  assert.equal(lease.due(), true)
})

test('expired signatures and gateway disconnects are recoverable; malformed PDFs are not', () => {
  assert.equal(isPdfContentRequestError({ status: 401 }), true)
  assert.equal(isPdfContentRequestError(new Error('Unexpected server response (502) while retrieving PDF')), true)
  assert.equal(isPdfContentRequestError(new TypeError('Failed to fetch')), true)
  assert.equal(isPdfContentRequestError(new Error('Invalid PDF structure')), false)
})

test('two failing facing pages share one recovery and persistent failures are bounded', () => {
  let time = 0
  const lease = createPdfContentRecovery(() => time)
  assert.equal(lease.recover({ status: 401 }), true)
  assert.equal(lease.recover({ status: 401 }), false)
  for (time = 5000; time <= 10000; time += 5000) assert.equal(lease.recover({ status: 502 }), true)
  assert.equal(lease.recover({ status: 502 }), false)
  time = 130000
  assert.equal(lease.recover({ status: 502 }), true)
})

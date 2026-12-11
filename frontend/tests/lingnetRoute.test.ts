import assert from 'node:assert/strict'
import test from 'node:test'
import { lingnetCanonicalLocation, lingnetRouteFromHash } from '../src/plugins/modules/lingnet/route.ts'

test('Lingnet accepts session deep links and removes the consumed hash from the host address', () => {
  assert.equal(lingnetRouteFromHash('#dialogues/8f4b4e1a-2b3c-4d5e-8f90-123456789abc'),
    '#dialogues/8f4b4e1a-2b3c-4d5e-8f90-123456789abc')
  assert.equal(lingnetRouteFromHash('#sessions'), '#sessions')
  assert.equal(lingnetRouteFromHash('#sessions/codex/workbench'), '#sessions/codex/workbench')
  assert.equal(lingnetRouteFromHash('#collection/codex/workbench'), '#collection/codex/workbench')
  assert.equal(lingnetRouteFromHash('#node/peer'), '#node/peer')
  assert.equal(lingnetRouteFromHash('#settings/account'), undefined)
  assert.equal(lingnetRouteFromHash('#dialogues/'), undefined)
  assert.equal(lingnetRouteFromHash('x'.repeat(1025)), undefined)
  assert.equal(lingnetCanonicalLocation('/cluster/lingnet?ui=1#sessions/codex/workbench'), '/cluster/lingnet?ui=1')
  assert.equal(lingnetCanonicalLocation('/cluster/lingnet?ui=1'), '/cluster/lingnet?ui=1')
})

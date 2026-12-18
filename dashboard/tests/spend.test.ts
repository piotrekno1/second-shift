import assert from 'node:assert/strict'
import test from 'node:test'
import type { SpendCeiling } from '../src/types'
import { ceilingSentence, ceilingText, modelPriceLine } from '../src/utils/spend'

const priced: SpendCeiling = {
  kind: 'priced',
  model: 'claude-sonnet-4-6',
  token_budget: 2_000_000,
  max_usd: 2,
  limited_by: 'spend',
  input_usd_per_million: 3,
  output_usd_per_million: 15,
}

test('a priced model shows the most a run can spend and why', () => {
  assert.deepEqual(ceilingText(priced), {
    text: 'Up to $2.00',
    detail:
      'The spend limit stops a run at $2.00. claude-sonnet-4-6: $3.00 input and $15.00 output per million tokens.',
  })
  assert.match(
    ceilingText({ ...priced, max_usd: 1.1, limited_by: 'tokens' }).detail,
    /^The 2M token limit stops a run before the spend limit\./,
  )
  assert.equal(ceilingSentence(priced), 'It can spend up to $2.00 on claude-sonnet-4-6.')
  assert.equal(
    ceilingSentence(priced, 'Each run'),
    'Each run can spend up to $2.00 on claude-sonnet-4-6.',
  )
  assert.equal(
    modelPriceLine(priced),
    '$3.00 input and $15.00 output per million tokens. A run can spend up to $2.00.',
  )
})

test('unpriced and subscription runs are labelled, never $0', () => {
  const unpriced: SpendCeiling = {
    ...priced,
    kind: 'unpriced',
    model: 'llama-local',
    max_usd: null,
    limited_by: null,
    input_usd_per_million: null,
    output_usd_per_million: null,
  }
  assert.equal(ceilingText(unpriced).text, 'No known price')
  assert.equal(
    ceilingText(unpriced).detail,
    'llama-local has no known price, so only the 2M token limit stops a run.',
  )
  assert.equal(ceilingText({ ...unpriced, kind: 'subscription' }).text, 'Subscription')
  assert.equal(ceilingSentence(null), '')
})

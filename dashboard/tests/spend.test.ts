import assert from 'node:assert/strict'
import test from 'node:test'
import type { SpendCeiling, SpendEstimate } from '../src/types'
import {
  ceilingSentence,
  ceilingText,
  estimateSentence,
  estimateText,
  modelPriceLine,
  spendLimitNote,
} from '../src/utils/spend'

const priced: SpendCeiling = {
  kind: 'priced',
  model: 'claude-sonnet-4-6',
  token_budget: 2_000_000,
  max_usd: 2,
  limited_by: 'spend',
  input_usd_per_million: 3,
  output_usd_per_million: 15,
  enforced: true,
  login: '',
}

test('a priced model shows the most a run can spend and why', () => {
  assert.deepEqual(ceilingText(priced), {
    text: 'Up to $2.00',
    detail:
      'The spend limit stops a run at $2.00. claude-sonnet-4-6: $3.00 input and $15.00 output per million tokens.',
    source: 'claude-sonnet-4-6',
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

test('a Codex key shows prices but promises no limit', () => {
  const codex: SpendCeiling = { ...priced, model: 'gpt-5.4', max_usd: null, enforced: false }
  assert.equal(ceilingText(codex).text, 'No firm limit')
  assert.match(ceilingText(codex).detail, /can’t stop a run early.*gpt-5\.4: \$3\.00 input/)
  assert.match(ceilingSentence(codex), /only when it finishes/)
  assert.equal(
    modelPriceLine(codex),
    '$3.00 input and $15.00 output per million tokens. Token and spend limits can’t stop a run early.',
  )
  assert.match(modelPriceLine({ ...codex, kind: 'unpriced', max_usd: null }), /^No known price\./)
  assert.match(spendLimitNote(codex), /too late/)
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
  const subscription: SpendCeiling = { ...unpriced, kind: 'subscription', login: 'Team plan' }
  assert.deepEqual(ceilingText(subscription), {
    text: 'No extra cost',
    detail:
      "Runs use the Team plan subscription's allowance, so the spend limit does not apply. The 2M token limit stops a run.",
    source: 'Uses Team plan',
  })
  assert.equal(
    ceilingSentence(subscription),
    'It uses the Team plan subscription, at no extra cost.',
  )
  assert.match(
    ceilingText({ ...subscription, enforced: false }).detail,
    /token limit can’t stop a run early/,
  )
  assert.match(spendLimitNote({ ...subscription, enforced: false }), /^Does not apply/)
  assert.equal(
    spendLimitNote(subscription),
    'Does not apply: this job runs on the Team plan subscription.',
  )
  assert.equal(spendLimitNote(unpriced), '')
  assert.equal(ceilingSentence(null), '')
})

const estimate: SpendEstimate = {
  runs: 8,
  model: 'deepseek-chat',
  typical_tokens: 1_100_000,
  highest_tokens: 1_400_000,
  typical_usd: 0.42,
  highest_usd: 0.9,
}

test('recent runs show the typical and the highest at the current price', () => {
  assert.deepEqual(estimateText(estimate, priced), {
    text: 'About $0.42',
    range: 'Highest $0.90 of 8 runs',
    detail:
      "The middle and the highest of the last 8 finished runs, priced at deepseek-chat's current rates.",
    reachesLimit: false,
  })
  assert.equal(estimateSentence(estimate), 'Recent runs cost about $0.42.')
  assert.equal(estimateSentence(null), '')
})

test('a highest run past the spend limit says the limit would stop it', () => {
  const dear = estimateText({ ...estimate, highest_usd: 2.54 }, { ...priced, max_usd: 2 })
  assert.equal(dear.range, 'Highest would reach the $2.00 limit')
  assert.equal(dear.reachesLimit, true)
  assert.match(dear.detail, /the highest cost \$2\.54, so the limit would stop a run like it/)
})

test('one run gives no range, and an unpriced model counts tokens', () => {
  assert.equal(estimateText({ ...estimate, runs: 1 }).range, 'From 1 run')
  const unpriced = { ...estimate, typical_usd: null, highest_usd: null }
  const tokens = estimateText(unpriced)
  assert.equal(tokens.text, 'About 1.1M tokens')
  assert.equal(tokens.range, 'Highest 1.4M of 8 runs')
  assert.equal(
    estimateText({ ...unpriced, highest_tokens: 2_000_000 }, priced).range,
    'Highest would reach the 2M token limit',
  )
  assert.equal(estimateSentence(unpriced), '')
})

test('an estimate never warns about a limit that cannot stop the run', () => {
  const codex: SpendCeiling = { ...priced, enforced: false }
  const dear = estimateText({ ...estimate, highest_usd: 2.54 }, codex)
  assert.equal(dear.reachesLimit, false)
  assert.equal(dear.range, 'Highest $2.54 of 8 runs')
  assert.doesNotMatch(dear.detail, /would stop/)
  const tokens = { ...estimate, typical_usd: null, highest_usd: null, highest_tokens: 9_000_000 }
  assert.equal(estimateText(tokens, codex).reachesLimit, false)
})

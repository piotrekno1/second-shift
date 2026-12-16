import assert from 'node:assert/strict'
import test from 'node:test'
import { parseRunCap, runUsageLabel, waitForCheck } from '../src/utils/agents'

test('usage without a cap counts runs', () => {
  assert.equal(runUsageLabel(1, null), '1 run in the last 24 hours')
  assert.equal(runUsageLabel(0, null), '0 runs in the last 24 hours')
})

test('usage with a cap shows both numbers', () => {
  assert.equal(runUsageLabel(3, 10), '3 of 10 runs in the last 24 hours')
  assert.equal(runUsageLabel(0, 1), '0 of 1 run in the last 24 hours')
})

test('an empty cap means no limit', () => {
  assert.deepEqual(parseRunCap('  '), { value: null, problem: null })
})

test('a whole number in range is a cap', () => {
  assert.deepEqual(parseRunCap(' 12 '), { value: 12, problem: null })
})

test('zero, fractions, text and values over the maximum are refused', () => {
  for (const draft of ['0', '2.5', '1001', 'ten']) {
    assert.match(parseRunCap(draft).problem ?? '', /whole number/)
  }
})

test('a check waits until the background check ends', async () => {
  let clock = 0
  const wait = {
    pollMs: 10,
    limitMs: 100,
    sleep: async (ms: number) => {
      clock += ms
    },
    now: () => clock,
  }
  const answers = [{ checking: true }, { checking: false, ok: true }]
  const done = await waitForCheck({ checking: true, ok: false }, async () => answers.shift(), wait)
  assert.deepEqual(done, { checking: false, ok: true })

  await assert.rejects(
    waitForCheck({ checking: true }, async () => ({ checking: true }), wait),
    /still running/,
  )
  await assert.rejects(
    waitForCheck({ checking: true }, async () => undefined, wait),
    /removed/,
  )
})

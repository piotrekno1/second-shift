import assert from 'node:assert/strict'
import test, { type TestContext } from 'node:test'
import { effectScope, nextTick, ref } from 'vue'

import { useRefreshAt } from '../src/composables/useRefreshAt'

const HOUR = 60 * 60 * 1000

function start(t: TestContext, until: string) {
  t.mock.timers.enable({ apis: ['setTimeout', 'Date'], now: new Date('2026-12-28T10:00:00Z') })
  const time = ref<string | null>(until)
  const refresh = t.mock.fn(() => {})
  const scope = effectScope()
  scope.run(() => useRefreshAt(() => time.value, refresh))
  return { time, scope, calls: () => refresh.mock.callCount() }
}

test('refreshes once the time has passed, and stops when it is gone', async (t) => {
  const { time, calls } = start(t, '2026-12-28T11:00:00Z')
  t.mock.timers.tick(HOUR - 1000)
  assert.equal(calls(), 0)
  t.mock.timers.tick(5000)
  assert.equal(calls(), 1)
  // The server's clock is behind, so it still gives the same time.
  t.mock.timers.tick(60_000)
  assert.equal(calls(), 2)
  time.value = null
  await nextTick()
  t.mock.timers.tick(HOUR)
  assert.equal(calls(), 2)
})

test('waits for a reset a month away', (t) => {
  const { calls } = start(t, '2027-01-28T10:00:00Z')
  for (let day = 0; day < 30; day++) t.mock.timers.tick(24 * HOUR)
  assert.equal(calls(), 0)
  t.mock.timers.tick(24 * HOUR)
  t.mock.timers.tick(HOUR)
  assert.ok(calls() > 0)
})

test('stops with the page', (t) => {
  const { scope, calls } = start(t, '2026-12-28T11:00:00Z')
  scope.stop()
  t.mock.timers.tick(2 * HOUR)
  assert.equal(calls(), 0)
})

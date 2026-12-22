import assert from 'node:assert/strict'
import test from 'node:test'

import {
  connectionHealth,
  fixLabel,
  isFailing,
  replaceable,
  rowName,
  rowStatus,
  sourceDisconnectLine,
  sourceImpact,
  testLabel,
} from '../src/utils/connectionRow'
import {
  accountWithoutApp,
  connected,
  githubAccounts,
  githubTools,
  healthyToken,
  noAppAccess,
  ownerAccess,
  readOnlyAccess,
  services,
} from '../src/views/gallery/connections'

const [app, expiring, expired, missingAccess] = githubAccounts.map((item) => item.connection)
const [failedApi, failedWebhook, expiredService, revoked, failedCall, untriedApi, unchecked] =
  services

test('offers one fix, and only when something is wrong', () => {
  assert.equal(fixLabel(connected, ownerAccess), null)
  assert.equal(fixLabel(healthyToken, ownerAccess), null)
  assert.equal(fixLabel(failedApi!, ownerAccess), 'Check again')
  assert.equal(fixLabel(failedWebhook!, ownerAccess), 'Send test')
  assert.equal(fixLabel(failedCall!, ownerAccess), 'Check again')
  assert.equal(fixLabel(untriedApi!, ownerAccess), null)
  assert.equal(fixLabel(expiredService!, ownerAccess), 'Reconnect')
  assert.equal(fixLabel(revoked!, ownerAccess), 'Reconnect')
  assert.equal(fixLabel(expiring!, ownerAccess), 'Replace token')
  assert.equal(fixLabel(expired!, ownerAccess), 'Replace token')
  assert.equal(fixLabel(missingAccess!, ownerAccess), 'Check access')
})

test('a refused token is replaced, but missing features are not a token problem', () => {
  const refused = { ...healthyToken, last_check: failedApi!.last_check }
  assert.equal(fixLabel(refused, ownerAccess), 'Replace token')
  const gaps = { ...healthyToken, last_check: missingAccess!.last_check }
  assert.equal(fixLabel(gaps, ownerAccess), null)
})

test('people without the right to act get no fix and no check', () => {
  for (const item of [connected, ...services, app!, expiring!, expired!, missingAccess!]) {
    assert.equal(fixLabel(item, readOnlyAccess), null)
    assert.equal(testLabel(item, readOnlyAccess), null)
  }
  assert.equal(replaceable(healthyToken, readOnlyAccess), false)
})

test('an App account on a server with no App says why instead of offering checks', () => {
  assert.equal(testLabel(accountWithoutApp, noAppAccess), null)
  assert.equal(fixLabel(accountWithoutApp, noAppAccess), null)
  assert.deepEqual(rowStatus(accountWithoutApp, noAppAccess), {
    status: 'error',
    label: 'Cannot sync',
  })
  assert.equal(
    sourceImpact(accountWithoutApp, [], noAppAccess, false),
    'This server has no GitHub App configured.',
  )
})

test('names the check after what it checks', () => {
  assert.equal(testLabel(connected, ownerAccess), 'Check tools')
  assert.equal(testLabel(failedApi!, ownerAccess), 'Check operations')
  assert.equal(testLabel(failedWebhook!, ownerAccess), 'Send test')
  assert.equal(testLabel(app!, ownerAccess), 'Check access')
  assert.equal(testLabel(revoked!, ownerAccess), null)
})

test('the status says what failed', () => {
  assert.equal(rowStatus(failedApi!, ownerAccess).label, 'Check failed')
  assert.equal(rowStatus(failedWebhook!, ownerAccess).label, 'Delivery failed')
  assert.equal(rowStatus(expired!, ownerAccess).label, 'Token expired')
  assert.equal(rowStatus(githubTools, ownerAccess).label, 'On')
  assert.deepEqual(rowStatus(revoked!, ownerAccess), { status: 'revoked' })
  assert.equal(rowStatus(failedCall!, ownerAccess).label, 'Last call failed')
  assert.equal(rowStatus(untriedApi!, ownerAccess).label, 'Not tried yet')
  assert.equal(rowStatus(unchecked!, ownerAccess).label, 'Not checked')
})

test('GitHub rows leave GitHub out of the account name', () => {
  assert.equal(rowName(app!), 'acme')
  assert.equal(rowName(githubTools), 'GitHub tools')
  assert.equal(rowName(connected), 'Sentry')
})

test('says what a broken or disconnected account stops', () => {
  assert.equal(sourceImpact(app!, ['acme/api'], ownerAccess, true), '')
  assert.equal(sourceImpact(expired!, [], ownerAccess, true), '')
  assert.equal(
    sourceImpact(expired!, ['a/b'], ownerAccess, true),
    'This repository cannot sync. Its jobs cannot use GitHub tools.',
  )
  assert.equal(
    sourceImpact(expired!, ['a/b', 'a/c'], ownerAccess, false),
    'These repositories cannot sync.',
  )
  assert.equal(
    sourceDisconnectLine(healthyToken, ['a/b'], ownerAccess),
    'a/b will stop syncing. This cannot be undone. To change the token, use Replace token.',
  )
  assert.equal(sourceDisconnectLine(app!, [], ownerAccess), 'This cannot be undone.')
})

test('the newest evidence decides whether a connection works', () => {
  const at = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString()
  const run = (minutes: number) => ({ at: at(minutes), message: '', run_id: 1, run_name: 'Run' })
  const health = (
    base: typeof connected,
    ok: boolean | null,
    success: number | null,
    failure: number | null,
  ) =>
    connectionHealth({
      ...base,
      last_check: ok === null ? null : { ...connected.last_check!, ok, checked_at: at(10) },
      usage: {
        ...connected.usage!,
        last_success: success === null ? null : run(success),
        last_failure: failure === null ? null : run(failure),
      },
    })
  assert.equal(health(connected, true, null, null), 'working')
  assert.equal(health(connected, null, null, null), 'untried')
  assert.equal(health(connected, true, null, 5), 'call_failed')
  assert.equal(health(connected, true, null, 20), 'working')
  assert.equal(health(connected, false, 5, null), 'working')
  assert.equal(health(connected, false, 20, null), 'check_failed')
  // Loading an API's spec does not try its credential.
  assert.equal(health(untriedApi!, true, null, null), 'untried')
  assert.equal(health(untriedApi!, true, null, 20), 'call_failed')
  assert.equal(health(untriedApi!, true, 5, 20), 'working')
  // A webhook's deliveries are its check.
  assert.equal(health(failedWebhook!, true, null, 5), 'working')
})

test('counts what is broken, not what was disconnected on purpose', () => {
  assert.equal(isFailing(revoked!, ownerAccess), false)
  assert.equal(isFailing(failedCall!, ownerAccess), false)
  assert.equal(isFailing(unchecked!, ownerAccess), false)
  assert.equal(isFailing(failedApi!, ownerAccess), true)
  assert.equal(isFailing(expired!, ownerAccess), true)
  assert.equal(isFailing(accountWithoutApp, noAppAccess), true)
  assert.equal(isFailing(accountWithoutApp, ownerAccess), false)
})

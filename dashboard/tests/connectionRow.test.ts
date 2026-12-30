import assert from 'node:assert/strict'
import test from 'node:test'

import {
  connectionHealth,
  connectionJobs,
  failingToolLine,
  fixLabel,
  jobLabel,
  isFailing,
  replaceable,
  rowRank,
  rowStatus,
  sourceDisconnectLine,
  sourceImpact,
  testLabel,
  toolCallsLine,
  writingTools,
} from '../src/utils/connectionRow'
import {
  accountWithoutApp,
  connected,
  customServer,
  githubAccounts,
  healthyToken,
  mixedNeeds,
  noAppAccess,
  otherKindNeeds,
  ownerAccess,
  readOnlyAccess,
  services,
  unmetNeeds,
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
    sourceImpact(accountWithoutApp, [], noAppAccess),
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
  assert.deepEqual(rowStatus(revoked!, ownerAccess), { status: 'revoked' })
  assert.equal(rowStatus(failedCall!, ownerAccess).label, 'Last call failed')
  assert.equal(rowStatus(untriedApi!, ownerAccess).label, 'Not tried yet')
  assert.equal(rowStatus(unchecked!, ownerAccess).label, 'Not checked')
})

test('says what a broken or disconnected account stops', () => {
  assert.equal(sourceImpact(app!, ['acme/api'], ownerAccess), '')
  assert.equal(sourceImpact(expired!, [], ownerAccess), '')
  assert.equal(sourceImpact(expired!, ['a/b'], ownerAccess), 'This repository cannot sync.')
  assert.equal(
    sourceImpact(expired!, ['a/b', 'a/c'], ownerAccess),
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

test('what jobs ask for shows once the connection itself works', () => {
  assert.equal(rowStatus(connected, ownerAccess, mixedNeeds).label, 'Needs approval')
  assert.equal(rowStatus(unchecked!, ownerAccess, mixedNeeds).label, 'Needs approval')
  assert.equal(rowStatus(failedCall!, ownerAccess, mixedNeeds).label, 'Last call failed')
  assert.equal(rowStatus(connected, ownerAccess, unmetNeeds).label, 'Needs attention')
  assert.equal(fixLabel(connected, ownerAccess, unmetNeeds), 'Edit')
  assert.equal(fixLabel(connected, ownerAccess, mixedNeeds), null)
})

test('jobs are listed by what the owner decided', () => {
  const { approved, waiting, denied } = connectionJobs(customServer, mixedNeeds)
  assert.deepEqual(
    [approved, waiting, denied].map((jobs) => jobs.map((job) => job.job_name)),
    [['Triage new issues'], ['Weekly error report'], ['Release notes']],
  )
  const twin = { ...approved[0]!, repository: 'acme/website' }
  assert.equal(jobLabel(twin, [approved[0]!, twin]), 'Triage new issues (acme/website)')
  assert.equal(jobLabel(twin, [twin]), 'Triage new issues')
})

test('a job that asks for another kind of connection is blocked, not waiting for approval', () => {
  const { waiting, blocked } = connectionJobs(connected, [...mixedNeeds, ...otherKindNeeds])
  assert.deepEqual(
    [waiting, blocked].map((jobs) => jobs.map((job) => job.job_name)),
    [['Weekly error report'], ['Triage new issues']],
  )
  assert.equal(rowStatus(connected, ownerAccess, otherKindNeeds).label, 'Needs attention')
  // Editing cannot change a connection's kind or name.
  assert.equal(fixLabel(connected, ownerAccess, otherKindNeeds), null)
})

test('problems sort first, and what nobody needs sorts last', () => {
  const ranks = [
    rowRank(failedApi!, ownerAccess, []),
    rowRank(failedCall!, ownerAccess, []),
    rowRank(expiring!, ownerAccess, []),
    rowRank(connected, ownerAccess, mixedNeeds),
    rowRank(connected, ownerAccess, []),
    rowRank(revoked!, ownerAccess, []),
  ]
  assert.deepEqual(ranks, [0, 1, 1, 2, 3, 4])
  // Jobs still ask for this one.
  assert.equal(rowRank(revoked!, ownerAccess, mixedNeeds), 0)
})

test('marks the asked tools that may change data', () => {
  assert.deepEqual(writingTools(customServer, ['create_issue', 'list_issues']), ['create_issue'])
  assert.deepEqual(writingTools(customServer, ['list_issues']), [])
  // A built-in provider keeps no list of its own. All its tools only read.
  assert.deepEqual(writingTools(connected, ['search_issues']), [])
})

test('the calls of the last 30 days are counted, with failures only when there are some', () => {
  const calls = customServer.usage!.tool_calls_30d!
  assert.equal(toolCallsLine(calls), '1,369 tool calls in 30 days, 33 failed')
  assert.equal(toolCallsLine({ ...calls, calls: 1, failed: 0 }), '1 tool call in 30 days')
  assert.equal(toolCallsLine({ ...calls, calls: 0, failed: 0 }), '')
  assert.equal(toolCallsLine(null), '')
  assert.deepEqual(calls.failing_tools.map(failingToolLine), [
    '32 of 1,184 failed, 2 not sent',
    '1 of 185 failed',
    '1 not sent',
  ])
})

test('failed tool calls alone do not make a connection look broken', () => {
  const usage = {
    ...connected.usage!,
    tool_calls_30d: customServer.usage!.tool_calls_30d,
  }
  assert.equal(connectionHealth({ ...connected, usage }), 'working')
})

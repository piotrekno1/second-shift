import assert from 'node:assert/strict'
import test from 'node:test'
import type { JobForecast, SpendReport } from '../src/types'
import {
  atLimitsNote,
  expectedRuns,
  forecastText,
  limitsNote,
  scheduleChange,
  scheduleInSentence,
  leftOut,
  modelDetail,
  monthName,
  roughCost,
  spentText,
} from '../src/utils/forecast'

const job: JobForecast = {
  job_id: 1,
  job: 'Docs drift',
  repository_id: 1,
  repository: 'acme/web',
  paused: false,
  removed: false,
  spend_usd: 1.8,
  priced_runs: 3,
  unpriced_runs: 0,
  subscription_runs: 0,
  basis: 'recent',
  scheduled_runs: 30,
  triggered_runs: 0,
  typical_usd: 0.55,
  monthly_usd: 16.5,
  rest_of_month_usd: 11.55,
  forecast_usd: 13.35,
  schedule_changed_at: null,
  previous_cron: '',
  previous_timezone: '',
  previous_monthly_usd: null,
}

const report: SpendReport = {
  month_start: '2026-12-01T00:00:00Z',
  month_end: '2027-01-01T00:00:00Z',
  previous_month_start: '2026-11-01T00:00:00Z',
  spend_usd: 1.8,
  forecast_usd: 13.35,
  at_limits_usd: 0,
  at_limits_jobs: 0,
  unpriced_runs: 0,
  subscription_runs: 0,
  ad_hoc_spend_usd: 0,
  ad_hoc_runs: 0,
  monthly_limit_cents: null,
  repositories: [],
  models: [],
  days: [],
}

test('a priced job forecasts its month from the runs it should make', () => {
  assert.deepEqual(forecastText(job), {
    text: 'About $13',
    detail: 'About $17 a month: 30 scheduled runs, $0.55 each',
  })
  assert.deepEqual(spentText(job), { text: '$1.80', detail: '3 runs this month' })
  assert.equal(monthName(report), 'December')
})

test('forecasts round to dollars once cents stop mattering', () => {
  assert.equal(roughCost(51.67), '$52')
  assert.equal(roughCost(1234.5), '$1,235')
  assert.equal(roughCost(2.14), '$2.14')
})

test('runs started by hand or a webhook keep their pace', () => {
  assert.equal(
    expectedRuns({ ...job, scheduled_runs: 0, triggered_runs: 4 }),
    '4 runs at the recent pace',
  )
  assert.equal(expectedRuns({ ...job, triggered_runs: 2.4 }), '30 scheduled runs and 2 other')
})

test('a job without priced runs shows its worst case and needs a look', () => {
  const limit = forecastText({
    ...job,
    basis: 'limit',
    spend_usd: 0,
    typical_usd: null,
    monthly_usd: 60,
    rest_of_month_usd: 42,
    forecast_usd: 0,
  })
  assert.equal(limit.text, 'Up to $42')
  assert.equal(limit.warn, true)
  assert.match(limit.detail, /No priced runs yet/)
  assert.equal(forecastText({ ...job, basis: 'subscription' }).text, 'No extra cost')
  assert.equal(forecastText({ ...job, basis: 'unpriced' }).text, 'No known price')
  assert.equal(forecastText({ ...job, basis: 'uncapped' }).text, 'No estimate yet')
  const idle = { ...job, basis: 'none' as const, spend_usd: 0 }
  assert.equal(forecastText(idle).text, 'No runs expected')
  assert.equal(forecastText(idle).detail, 'No schedule, and no other runs in 30 days')
  assert.equal(forecastText({ ...idle, paused: true }).detail, 'Paused')
  assert.match(forecastText({ ...idle, removed: true }).detail, /^Removed/)
  assert.deepEqual(forecastText({ ...idle, paused: true, spend_usd: 2.24 }), {
    text: '$2.24',
    detail: 'Paused, so no more runs',
  })
})

test('the totals say which runs they leave out', () => {
  assert.equal(leftOut(report), '')
  assert.equal(
    leftOut({ ...report, unpriced_runs: 2, subscription_runs: 1 }),
    'Leaves out 2 runs with no known price and 1 run on a subscription.',
  )
  assert.equal(atLimitsNote(report), '')
  assert.equal(
    atLimitsNote({ ...report, at_limits_jobs: 2, at_limits_usd: 42 }),
    '2 jobs have no priced runs yet. They could add up to $42.',
  )
  const limited = { ...job, job: 'Release readiness', basis: 'limit' as const }
  const repositories = [
    {
      repository_id: 1,
      repository: 'acme/web',
      spend_usd: 0,
      forecast_usd: 0,
      jobs: [job, limited],
    },
  ]
  assert.equal(
    atLimitsNote({ ...report, at_limits_jobs: 1, at_limits_usd: 18, repositories }),
    'Release readiness has no priced runs yet. It could add up to $18.',
  )
  assert.equal(spentText({ ...job, unpriced_runs: 1 }).text, '≥$1.80')
})

test('a model row counts runs and requests', () => {
  const row = {
    connection_id: 1,
    connection: 'Anthropic',
    model: 'claude-sonnet-5-5',
    spend_usd: 1,
    runs: 2,
    requests: 40,
    unpriced_requests: 0,
  }
  assert.equal(modelDetail(row), '2 runs · 40 requests')
  assert.equal(
    modelDetail({ ...row, unpriced_requests: 3 }),
    '2 runs · 40 requests · 3 with no known price',
  )
  // An agent on an API key reports a run's total, not its requests.
  assert.equal(modelDetail({ ...row, requests: 0 }), '2 runs')
})

test('a schedule change says what it does to the month', () => {
  const now = Date.parse('2026-12-10T12:00:00Z')
  assert.equal(scheduleChange(job, now), null)
  const changed = {
    ...job,
    schedule_changed_at: '2026-12-08T12:00:00Z',
    previous_cron: '0 9 * * 1',
    previous_timezone: 'UTC',
    previous_monthly_usd: 2.2,
  }
  assert.deepEqual(scheduleChange(changed, now), {
    when: '2 days ago',
    after: 'about $17',
    before: '$2.20',
    raised: true,
  })
  assert.equal(scheduleChange({ ...changed, previous_monthly_usd: 40 }, now)?.raised, false)
  assert.equal(scheduleInSentence('Daily at 07:00'), 'daily at 07:00')
  assert.equal(scheduleInSentence('Mondays at 09:00'), 'Mondays at 09:00')
  assert.equal(scheduleInSentence(''), 'no schedule')
})

test('Run limits shows the month at this pace and at the limit', () => {
  assert.equal(limitsNote(job, 2), 'About $17 a month at this pace, at most $60 at this limit.')
  assert.equal(limitsNote(job, null), 'About $17 a month at this pace.')
  assert.equal(
    limitsNote({ ...job, basis: 'limit', monthly_usd: 60 }, 2),
    'No priced runs yet. At most $60 a month at this limit.',
  )
  assert.equal(limitsNote({ ...job, scheduled_runs: 0 }, 2), '')
  assert.equal(limitsNote({ ...job, basis: 'subscription' }, null), '')
})

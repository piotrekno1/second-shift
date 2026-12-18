import assert from 'node:assert/strict'
import test from 'node:test'
import type { JobForecast, SpendReport } from '../src/types'
import {
  atLimitsNote,
  expectedRuns,
  forecastText,
  leftOut,
  modelDetail,
  monthName,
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
}

const report: SpendReport = {
  month_start: '2026-12-01T00:00:00Z',
  month_end: '2027-01-01T00:00:00Z',
  spend_usd: 1.8,
  forecast_usd: 13.35,
  at_limits_usd: 0,
  at_limits_jobs: 0,
  unpriced_runs: 0,
  subscription_runs: 0,
  ad_hoc_spend_usd: 0,
  ad_hoc_runs: 0,
  repositories: [],
  models: [],
}

test('a priced job forecasts its month from the runs it should make', () => {
  assert.deepEqual(forecastText(job), {
    text: '$16.50 a month',
    detail: '30 scheduled runs, about $0.55 each',
  })
  assert.deepEqual(spentText(job), { text: '$1.80', detail: '3 runs this month' })
  assert.equal(monthName(report), 'December')
})

test('runs started by hand or a webhook keep their pace', () => {
  assert.equal(
    expectedRuns({ ...job, scheduled_runs: 0, triggered_runs: 4 }),
    '4 runs at the recent pace',
  )
  assert.equal(expectedRuns({ ...job, triggered_runs: 2.4 }), '30 scheduled runs and 2 other')
})

test('a job without priced runs shows its worst case and needs a look', () => {
  const limit = forecastText({ ...job, basis: 'limit', typical_usd: null, monthly_usd: 60 })
  assert.equal(limit.text, 'Up to $60.00 a month')
  assert.equal(limit.warn, true)
  assert.match(limit.detail, /No priced runs yet/)
  assert.equal(forecastText({ ...job, basis: 'subscription' }).text, 'No extra cost')
  assert.equal(forecastText({ ...job, basis: 'unpriced' }).text, 'No known price')
  const idle = { ...job, basis: 'none' as const }
  assert.equal(forecastText(idle).text, 'No runs expected')
  assert.equal(forecastText(idle).detail, 'No schedule, and no other runs in 30 days')
  assert.equal(forecastText({ ...idle, paused: true }).detail, 'Paused')
  assert.match(forecastText({ ...idle, removed: true }).detail, /^Removed/)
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
    '2 jobs have no priced runs yet, so the forecast leaves them out. At the spend limit, they could add up to $42.00 more this month.',
  )
  assert.match(
    atLimitsNote({ ...report, at_limits_jobs: 1, at_limits_usd: 18 }),
    /leaves it out\. At the spend limit, it could add up to \$18\.00/,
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
})

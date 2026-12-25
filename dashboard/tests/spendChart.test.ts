import assert from 'node:assert/strict'
import test from 'node:test'
import type { SpendReport } from '../src/types'
import { lastMonthBy, monthCurves, moneyTicks, ordinal, tickLabel } from '../src/utils/spendChart'

function report(days: [string, number][]): SpendReport {
  return {
    // Warsaw time: the dates are the server's, whatever the browser's zone.
    month_start: '2026-12-01T00:00:00+01:00',
    month_end: '2027-01-01T00:00:00+01:00',
    previous_month_start: '2026-11-01T00:00:00+01:00',
    spend_usd: 0.9,
    forecast_usd: 12,
    at_limits_usd: 0,
    at_limits_jobs: 0,
    unpriced_runs: 0,
    subscription_runs: 0,
    ad_hoc_spend_usd: 0,
    ad_hoc_runs: 0,
    monthly_limit_cents: null,
    repositories: [],
    models: [],
    days: days.map(([day, spend_usd]) => ({ day, spend_usd })),
  }
}

test('each month is added up day by day', () => {
  const november = Array.from({ length: 30 }, (_, index): [string, number] => [
    `2026-11-${String(index + 1).padStart(2, '0')}`,
    index === 2 ? 0.6 : 0,
  ])
  const curves = monthCurves(
    report([...november, ['2026-12-01', 0], ['2026-12-02', 0.4], ['2026-12-03', 0.5]]),
  )
  assert.equal(curves.daysInMonth, 31)
  assert.equal(curves.daysInLastMonth, 30)
  assert.deepEqual(
    curves.thisMonth.map((point) => [point.day, point.total]),
    [
      [1, 0],
      [2, 0.4],
      [3, 0.9],
    ],
  )
  assert.equal(curves.lastMonth.length, 30)
  assert.equal(curves.spent, 0.9)
  assert.equal(curves.forecast, 12)
  assert.equal(lastMonthBy(curves, 2), 0)
  assert.equal(lastMonthBy(curves, 3), 0.6)
  // November had no 31st: its total stands in.
  assert.equal(lastMonthBy(curves, 31), 0.6)
})

test('a last month with no spend gives nothing to compare', () => {
  for (const days of [
    [['2026-12-01', 1]],
    [
      ['2026-11-30', 0],
      ['2026-12-01', 1],
    ],
  ] as [string, number][][]) {
    const curves = monthCurves(report(days))
    assert.deepEqual(curves.lastMonth, [])
    assert.equal(lastMonthBy(curves, 1), null)
  }
})

test('the dollar axis has round steps, cents only when small', () => {
  assert.deepEqual(moneyTicks(0), [0, 1])
  assert.deepEqual(moneyTicks(1.8), [0, 0.5, 1, 1.5, 2])
  assert.deepEqual(moneyTicks(17), [0, 5, 10, 15, 20])
  assert.deepEqual(moneyTicks(20), [0, 5, 10, 15, 20])
  assert.deepEqual(moneyTicks(1234), [0, 500, 1000, 1500])
  assert.deepEqual([0, 0.5, 2, 20, 1500].map(tickLabel), ['$0', '$0.50', '$2', '$20', '$1.5k'])
})

test('days of the month read as ordinals', () => {
  assert.deepEqual([1, 2, 3, 4, 11, 12, 13, 21, 22, 23, 31].map(ordinal), [
    '1st',
    '2nd',
    '3rd',
    '4th',
    '11th',
    '12th',
    '13th',
    '21st',
    '22nd',
    '23rd',
    '31st',
  ])
})

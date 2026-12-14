import assert from 'node:assert/strict'
import test from 'node:test'
import { countTicks, finishedCount, pairWeeks, type DayCounts } from '../src/utils/chart'

test('countTicks picks round steps that cover the tallest bar', () => {
  assert.deepEqual(countTicks(0), [0, 1])
  assert.deepEqual(countTicks(3), [0, 1, 2, 3])
  assert.deepEqual(countTicks(7), [0, 2, 4, 6, 8])
  assert.deepEqual(countTicks(11), [0, 5, 10, 15])
  assert.deepEqual(countTicks(40), [0, 10, 20, 30, 40])
})

function day(date: string, succeeded = 0, failed = 0, canceled = 0): DayCounts {
  return { day: date, succeeded, failed, canceled }
}

test('pairs each day of this week with the same weekday last week', () => {
  const days = Array.from({ length: 14 }, (_, index) =>
    day(`2026-12-${String(index + 1).padStart(2, '0')}`, index, index % 2),
  )
  const week = pairWeeks(days)
  assert.equal(week.length, 7)
  assert.equal(week[0]!.day.day, '2026-12-08')
  assert.equal(week[0]!.lastWeek, finishedCount(days[0]!))
  assert.equal(week[6]!.day.day, '2026-12-14')
  assert.equal(week[6]!.lastWeek, finishedCount(days[6]!))
})

test('leaves last week unknown when the days do not reach back', () => {
  const week = pairWeeks([day('2026-12-13', 1), day('2026-12-14', 2)])
  assert.deepEqual(
    week.map((item) => item.lastWeek),
    [null, null],
  )
})

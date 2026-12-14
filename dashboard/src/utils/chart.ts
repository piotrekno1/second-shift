/** Round gridlines for a count axis: a 1, 2 or 5 step, at most five lines. */
export function countTicks(max: number): number[] {
  const rough = Math.max(max, 1) / 4
  const magnitude = 10 ** Math.floor(Math.log10(rough))
  const step = Math.max(
    1,
    [1, 2, 5, 10].map((factor) => factor * magnitude).find((value) => value >= rough) ?? 1,
  )
  const top = Math.max(step, Math.ceil(max / step) * step)
  return Array.from({ length: top / step + 1 }, (_, index) => index * step)
}

export interface DayCounts {
  day: string
  succeeded: number
  failed: number
  canceled: number
}

/** One day of this week, with the same weekday a week earlier. */
export interface WeekDay {
  day: DayCounts
  /** Finished runs on the same weekday last week. Null when the data does not reach back. */
  lastWeek: number | null
}

export function finishedCount(day: DayCounts): number {
  return day.succeeded + day.failed + day.canceled
}

/** The last seven days, oldest first, each paired with the same weekday a week before. */
export function pairWeeks(days: DayCounts[]): WeekDay[] {
  const start = Math.max(0, days.length - 7)
  return days.slice(start).map((day, index) => {
    const earlier = days[start + index - 7]
    return { day, lastWeek: earlier ? finishedCount(earlier) : null }
  })
}

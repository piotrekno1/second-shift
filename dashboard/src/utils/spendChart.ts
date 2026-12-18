import type { SpendReport } from '../types'

/** Spend added up to the end of a day of the month, which starts at 1. */
export interface MonthPoint {
  day: number
  total: number
}

export interface MonthCurves {
  /** This month, through today. */
  thisMonth: MonthPoint[]
  /** All of last month. Empty when it spent nothing. */
  lastMonth: MonthPoint[]
  daysInMonth: number
  daysInLastMonth: number
  /** Spent so far, and the forecast for the whole month. */
  spent: number
  forecast: number
}

/** The server's local calendar date of an ISO time, e.g. "2026-12-01". */
function localDate(iso: string): string {
  return iso.slice(0, 10)
}

function daysBetween(from: string, to: string): number {
  return Math.round((Date.parse(`${to}T00:00:00Z`) - Date.parse(`${from}T00:00:00Z`)) / 86_400_000)
}

function addUp(days: { spend_usd: number }[]): MonthPoint[] {
  let total = 0
  return days.map((day, index) => {
    total += day.spend_usd
    return { day: index + 1, total }
  })
}

/** This month's and last month's spend, each added up day by day. */
export function monthCurves(report: SpendReport): MonthCurves {
  const start = localDate(report.month_start)
  const thisMonth = addUp(report.days.filter((day) => day.day >= start))
  const lastMonth = addUp(report.days.filter((day) => day.day < start))
  // A month with no spend, or before the workspace began, gives nothing to compare.
  const lastMonthSpent = lastMonth.some((point) => point.total > 0)
  return {
    thisMonth,
    lastMonth: lastMonthSpent ? lastMonth : [],
    daysInMonth: daysBetween(start, localDate(report.month_end)),
    daysInLastMonth: daysBetween(localDate(report.previous_month_start), start),
    spent: thisMonth[thisMonth.length - 1]?.total ?? 0,
    forecast: report.forecast_usd,
  }
}

/** Last month's spend up to the same day of the month, or its total if it was shorter. */
export function lastMonthBy(curves: MonthCurves, day: number): number | null {
  if (!curves.lastMonth.length) return null
  const point = curves.lastMonth[Math.min(day, curves.lastMonth.length) - 1]
  return point?.total ?? null
}

/** Round gridlines for a dollar axis: a 1, 2 or 5 step, at most five lines. */
export function moneyTicks(max: number): number[] {
  if (max <= 0) return [0, 1]
  const rough = max / 4
  const magnitude = 10 ** Math.floor(Math.log10(rough))
  const step =
    [1, 2, 5, 10].map((factor) => factor * magnitude).find((value) => value >= rough) ??
    10 * magnitude
  const lines = Math.ceil(max / step - 1e-9)
  return Array.from({ length: lines + 1 }, (_, index) => Number((index * step).toPrecision(12)))
}

/** A gridline label: "$0", "$0.50", "$20", "$1.5k". */
export function tickLabel(value: number): string {
  if (value >= 1000) return `$${Number((value / 1000).toPrecision(3))}k`
  if (value > 0 && value < 10 && !Number.isInteger(value)) return `$${value.toFixed(2)}`
  return `$${value}`
}

/** "1st", "2nd", "3rd", "11th", "22nd". */
export function ordinal(day: number): string {
  const teen = day % 100 >= 11 && day % 100 <= 13
  const suffix = teen ? 'th' : ({ 1: 'st', 2: 'nd', 3: 'rd' } as Record<number, string>)[day % 10]
  return `${day}${suffix ?? 'th'}`
}
